from collections import defaultdict
from datetime import timedelta
from secrets import token_urlsafe
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError

from services.api import models
from services.api.schemas import (
    ActivityKind,
    AdminActivity,
    AdminActivityItem,
    AdminPhoto,
    AdminScan,
    Asset,
    AssetEdit,
    Assignment,
    AuditEvent,
    Challenge,
    CreateAssignment,
    Finding,
    Group,
    History,
    Movement,
    Receipt,
    Registry,
    RegistryAsset,
    RegistryRoom,
    Scan,
    ScanReceipt,
    Snapshot,
    User,
)
from services.api.uow import UnitOfWork, UoWFactory
from shared.errors import ApiError
from shared.time import utc_now


def scan_receipt(event: models.AuditEvent) -> ScanReceipt:
    return ScanReceipt(
        id=event.id,
        client_event_id=event.payload["scan"]["client_event_id"],
        assignment_id=event.entity_id,
        created_at_server=event.created_at_server,
        match_status=event.payload["match_status"],
        asset=event.payload["asset"],
    )


def finding_receipt(event: models.AuditEvent) -> Receipt:
    return Receipt(
        id=event.id,
        client_event_id=event.payload["finding"]["client_event_id"],
        assignment_id=event.entity_id,
        created_at_server=event.created_at_server,
    )


def replay_event(
    event: models.AuditEvent, body: Scan | Finding
) -> ScanReceipt | Receipt:
    if isinstance(body, Finding):
        if event.event_type != "finding_recorded" or event.payload[
            "finding"
        ] != body.model_dump(mode="json"):
            raise ApiError(409, "Событие уже отправлено с другими данными.")
        return finding_receipt(event)
    if event.event_type != "scan_recorded" or event.payload["scan"] != body.model_dump(
        mode="json"
    ):
        raise ApiError(
            409, "Скан с этим идентификатором уже отправлен с другими данными."
        )
    return scan_receipt(event)


def require_assignment(
    uow: UnitOfWork, actor: User, id: UUID, *, lock: bool = False
) -> models.Assignment:
    if actor.role not in ("admin", "inspector", "reviewer"):
        raise ApiError(403, "Задания недоступны для этой роли.")
    assignment = uow.assignments.get(id, lock=lock)
    if assignment is None:
        raise ApiError(404, "Задание не найдено.")
    if actor.role == "inspector" and assignment.user_id != actor.id:
        raise ApiError(403, "У вас нет доступа к этому заданию.")
    if actor.role == "reviewer" and assignment.status not in ("submitted", "reviewed"):
        raise ApiError(403, "Задание ещё не передано на сверку.")
    return assignment


class AssignmentService:
    def __init__(self, uow: UoWFactory):
        self.uow = uow

    def registry(self, actor: User) -> Registry:
        if actor.role not in ("admin", "registry_reader", "registry_editor"):
            raise ApiError(403, "Нет доступа к реестру.")
        with self.uow() as uow:
            return Registry(
                assets=[
                    RegistryAsset.model_validate(a) for a in uow.registry.all_assets()
                ],
                rooms=[
                    RegistryRoom(id=r.id, label=f"{building} · {r.code} — {r.name}")
                    for r, building in uow.registry.rooms()
                ],
                movements=[
                    Movement(
                        asset_id=m.asset_id,
                        from_room_id=m.from_room_id,
                        to_room_id=m.to_room_id,
                        employee=username,
                        created_at_server=m.created_at_server,
                    )
                    for m, username in uow.registry.movements()
                ],
            )

    def edit_asset(self, actor: User, id: UUID, body: AssetEdit) -> RegistryAsset:
        if actor.role not in ("admin", "registry_editor"):
            raise ApiError(403, "Нет права редактировать реестр.")
        with self.uow() as uow:
            asset = uow.registry.asset(id, lock=True)
            if asset is None or uow.registry.room(body.room_id) is None:
                raise ApiError(404, "Объект или помещение не найдено.")
            if body.version != asset.version:
                raise ApiError(
                    409, "Карточка изменилась. Обновите реестр и проверьте данные."
                )
            if body.room_id != asset.room_id:
                uow.registry.transfer(asset, body.room_id, actor.id)
            asset.room_id = body.room_id
            asset.inventory_number = body.inventory_number.strip()
            asset.name = body.name.strip()
            asset.category = body.category
            asset.model = (body.model or "").strip() or None
            asset.serial_number = (body.serial_number or "").strip() or None
            asset.version += 1
            try:
                uow.commit()
            except IntegrityError as exc:
                if getattr(exc.orig, "sqlstate", None) != "23505":
                    raise
                raise ApiError(409, "Инвентарный номер уже занят.") from exc
            return RegistryAsset.model_validate(asset)

    def record_event(
        self, actor: User, body: Scan | Finding
    ) -> tuple[ScanReceipt | Receipt, bool]:
        if actor.role != "inspector":
            raise ApiError(403, "Фиксировать наблюдения может только инспектор.")
        try:
            with self.uow() as uow:
                assignment = require_assignment(
                    uow, actor, body.assignment_id, lock=True
                )
                existing = uow.assignments.audit_by_client(
                    actor.id, body.client_event_id
                )
                if existing is not None:
                    return replay_event(existing, body), False
                if assignment.status not in ("assigned", "in_progress"):
                    raise ApiError(409, "Задание уже передано на сверку.")
                if body.capture_id is not None:
                    capture = uow.captures.get(body.capture_id)
                    if capture is None or capture.assignment_id != assignment.id:
                        raise ApiError(404, "Фотография в этом задании не найдена.")
                snapshot = uow.assignments.snapshot(assignment.id)
                if snapshot is None:
                    raise ApiError(404, "Учётный состав задания не найден.")
                if isinstance(body, Finding):
                    if (
                        not body.comment.strip()
                        and body.asset_id is None
                        and body.capture_id is None
                    ):
                        raise ApiError(422, "Опишите найденный предмет.")
                    if body.asset_id is not None and not any(
                        a["id"] == str(body.asset_id) for a in snapshot.assets
                    ):
                        raise ApiError(404, "Объект не входит в задание.")
                    event = uow.assignments.audit(
                        assignment.id,
                        actor.id,
                        "finding_recorded",
                        {"finding": body.model_dump(mode="json")},
                        client_event_id=body.client_event_id,
                    )
                    assignment.status = "in_progress"
                    uow.commit()
                    return finding_receipt(event), True
                code = body.code.strip()
                matches = [
                    asset
                    for asset in snapshot.assets
                    if code in (asset["inventory_number"], asset.get("serial_number"))
                ]
                event = uow.assignments.audit(
                    assignment.id,
                    actor.id,
                    "scan_recorded",
                    {
                        "scan": body.model_dump(mode="json"),
                        "match_status": {0: "unknown", 1: "matched"}.get(
                            len(matches), "ambiguous"
                        ),
                        "asset": matches[0] if len(matches) == 1 else None,
                    },
                    client_event_id=body.client_event_id,
                )
                assignment.status = "in_progress"
                uow.commit()
                return scan_receipt(event), True
        except IntegrityError:
            with self.uow() as uow:
                existing = uow.assignments.audit_by_client(
                    actor.id, body.client_event_id
                )
                if existing is None:
                    raise
                return replay_event(existing, body), False

    def list(self, actor: User) -> list[Assignment]:
        with self.uow() as uow:
            return [
                Assignment.model_validate(item)
                for item in uow.assignments.list_for(actor)
            ]

    def activity(
        self, actor: User, kind: ActivityKind, search: str, page: int
    ) -> AdminActivity:
        if actor.role != "admin":
            raise ApiError(403, "Журнал сотрудников доступен администратору.")
        page_size = 30
        with self.uow() as uow:
            counts, rows = uow.assignments.activity(
                kind, search.strip(), (page - 1) * page_size, page_size
            )
            items = []
            for event, room_label, employee in rows:
                data = event.payload
                details: AdminScan | AdminPhoto
                if kind == "scan":
                    scan = data["scan"]
                    client_time = scan["created_at_client"]
                    details = AdminScan(
                        code=scan["code"],
                        code_type=scan["code_type"],
                        match_status=data["match_status"],
                        asset=data["asset"],
                        capture_id=scan["capture_id"],
                    )
                else:
                    client_time = data.get("captured_at_client")
                    details = AdminPhoto(
                        capture_id=data["capture_id"],
                        sha256=data["sha256"],
                        phash=data.get("phash"),
                        uniqueness=data.get("uniqueness"),
                    )
                items.append(
                    AdminActivityItem(
                        id=event.id,
                        assignment_id=event.entity_id,
                        employee=employee,
                        room_label=room_label,
                        received_at_server=event.created_at_server,
                        created_at_client=client_time,
                        details=details,
                    )
                )
        return AdminActivity(
            scans=counts[0],
            matched=counts[1],
            photos=counts[2],
            page_size=page_size,
            items=items,
        )

    def create(self, actor: User, body: CreateAssignment) -> Assignment:
        if actor.role != "admin":
            raise ApiError(403, "Создавать задания может только администратор.")
        with self.uow() as uow:
            room = uow.registry.room(body.room_id)
            campaign = uow.registry.campaign(body.campaign_id)
            user = uow.registry.user(body.user_id)
            if room is None or campaign is None or user is None:
                raise ApiError(404, "Кампания, аудитория или исполнитель не найдены.")
            if not user.is_active or user.role != "inspector":
                raise ApiError(422, "Выберите действующего инспектора.")

            assignment = models.Assignment(
                id=uuid4(), **body.model_dump(), room_label=f"{room.code} — {room.name}"
            )
            assets = uow.registry.assets(room.id)
            photo_ids: dict[UUID, list[UUID]] = defaultdict(list)
            for photo in uow.registry.photos([asset.id for asset in assets]):
                photo_ids[photo.asset_id].append(photo.id)
            snapshot_assets = [
                Asset.model_validate(
                    {
                        "id": asset.id,
                        "inventory_number": asset.inventory_number,
                        "category": asset.category,
                        "name": asset.name,
                        "model": asset.model,
                        "serial_number": asset.serial_number,
                        "room_id": asset.room_id,
                        "photo_ids": photo_ids[asset.id],
                    }
                ).model_dump(mode="json")
                for asset in assets
            ]
            groups = [
                Group.model_validate(group).model_dump(mode="json")
                for group in uow.registry.groups(room.id)
            ]
            issued_at = utc_now()
            valid_from = max(issued_at, campaign.starts_at)
            uow.assignments.create(
                assignment,
                models.ExpectedSnapshot(
                    assignment_id=assignment.id,
                    assets=snapshot_assets,
                    low_value_groups=groups,
                    challenge_code=token_urlsafe(18),
                    challenge_issued_at=issued_at,
                    challenge_valid_from=valid_from,
                    challenge_valid_until=valid_from + timedelta(hours=24),
                ),
            )
            uow.assignments.audit(
                assignment.id,
                actor.id,
                "assignment_created",
                body.model_dump(mode="json"),
            )
            result = Assignment.model_validate(assignment)
            uow.commit()
            return result

    def snapshot(self, actor: User, id: UUID) -> Snapshot:
        with self.uow() as uow:
            assignment = require_assignment(uow, actor, id)
            snapshot = uow.assignments.snapshot(id)
            if snapshot is None:
                raise ApiError(404, "Учётный состав задания не найден.")
            return Snapshot(
                assignment_id=id,
                snapshot_version=snapshot.snapshot_version,
                room_id=assignment.room_id,
                assets=snapshot.assets,
                low_value_groups=snapshot.low_value_groups,
                challenge=Challenge(
                    code=snapshot.challenge_code,
                    issued_at_server=snapshot.challenge_issued_at,
                    valid_from=snapshot.challenge_valid_from,
                    valid_until=snapshot.challenge_valid_until,
                ),
            )

    def history(self, actor: User, id: UUID) -> History:
        with self.uow() as uow:
            require_assignment(uow, actor, id)
            return History(
                assignment_id=id,
                events=[
                    AuditEvent.model_validate(event)
                    for event in uow.assignments.history(id)
                ],
            )
