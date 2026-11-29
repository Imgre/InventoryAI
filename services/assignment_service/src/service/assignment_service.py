from collections import defaultdict
from datetime import timedelta
from secrets import token_urlsafe
from uuid import UUID, uuid4

from services.api import models
from services.api.schemas import (
    Asset,
    Assignment,
    AuditEvent,
    Challenge,
    CreateAssignment,
    Group,
    History,
    Snapshot,
    User,
)
from services.api.uow import UnitOfWork, UoWFactory
from shared.errors import ApiError
from shared.time import utc_now


def require_assignment(
    uow: UnitOfWork, actor: User, id: UUID, *, lock: bool = False
) -> models.Assignment:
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

    def list(self, actor: User) -> list[Assignment]:
        with self.uow() as uow:
            return [
                Assignment.model_validate(item)
                for item in uow.assignments.list_for(actor)
            ]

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
