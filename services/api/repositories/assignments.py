from uuid import UUID

from sqlalchemy import Select, false, func, or_, select
from sqlalchemy.orm import Session

from ..models import Assignment, AuditEvent, ExpectedSnapshot
from ..models import User as UserModel
from ..schemas import ActivityKind, User

ACTIVITY_EVENTS = {"scan": "scan_recorded", "photo": "capture_uploaded"}


def scope(query: Select, actor: User) -> Select:
    if actor.role == "inspector":
        return query.where(Assignment.user_id == actor.id)
    if actor.role == "reviewer":
        return query.where(Assignment.status.in_(("submitted", "reviewed")))
    return query if actor.role == "admin" else query.where(false())


class AssignmentRepository:
    def __init__(self, session: Session):
        self.session = session

    def get(self, id: UUID, *, lock: bool = False) -> Assignment | None:
        return self.session.get(Assignment, id, with_for_update=lock)

    def list_for(self, actor: User) -> list[Assignment]:
        return list(
            self.session.scalars(
                scope(select(Assignment), actor).order_by(Assignment.id)
            )
        )

    def snapshot(self, id: UUID) -> ExpectedSnapshot | None:
        return self.session.get(ExpectedSnapshot, id)

    def create(self, assignment: Assignment, snapshot: ExpectedSnapshot) -> None:
        self.session.add(assignment)
        self.session.flush()
        self.session.add(snapshot)

    def audit(
        self,
        id: UUID,
        actor_id: UUID,
        event_type: str,
        payload: dict,
        *,
        client_event_id: UUID | None = None,
    ) -> AuditEvent:
        event = AuditEvent(
            entity_id=id,
            actor_id=actor_id,
            event_type=event_type,
            payload=payload,
            client_event_id=client_event_id,
        )
        self.session.add(event)
        return event

    def audit_by_client(
        self, actor_id: UUID, client_event_id: UUID
    ) -> AuditEvent | None:
        return self.session.scalar(
            select(AuditEvent).where(
                AuditEvent.actor_id == actor_id,
                AuditEvent.client_event_id == client_event_id,
            )
        )

    def history(self, id: UUID) -> list[AuditEvent]:
        return list(
            self.session.scalars(
                select(AuditEvent)
                .where(AuditEvent.entity_id == id)
                .order_by(AuditEvent.created_at_server, AuditEvent.id)
            )
        )

    def activity(self, kind: ActivityKind, search: str, offset: int, limit: int):
        events = (
            select(AuditEvent, Assignment.room_label, UserModel.username)
            .join(Assignment, AuditEvent.entity_id == Assignment.id)
            .join(UserModel, AuditEvent.actor_id == UserModel.id)
        )
        if search:
            fields = (
                UserModel.username,
                Assignment.room_label,
                AuditEvent.payload["scan"]["code"].as_string(),
                AuditEvent.payload["asset"]["name"].as_string(),
                AuditEvent.payload["asset"]["inventory_number"].as_string(),
                AuditEvent.payload["asset"]["serial_number"].as_string(),
            )
            events = events.where(
                or_(*(field.icontains(search, autoescape=True) for field in fields))
            )
        scans = AuditEvent.event_type == ACTIVITY_EVENTS["scan"]
        photos = AuditEvent.event_type == ACTIVITY_EVENTS["photo"]
        counts = self.session.execute(
            events.with_only_columns(
                func.count().filter(scans),
                func.count().filter(
                    scans, AuditEvent.payload["match_status"].as_string() == "matched"
                ),
                func.count().filter(photos),
                maintain_column_froms=True,
            ).where(or_(scans, photos))
        ).one()
        rows = self.session.execute(
            events.where(AuditEvent.event_type == ACTIVITY_EVENTS[kind])
            .order_by(AuditEvent.created_at_server.desc(), AuditEvent.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return counts, rows

    def allows_reference_photo(
        self, actor: User, asset_id: UUID, photo_id: UUID
    ) -> bool:
        snapshots = self.session.scalars(
            scope(
                select(ExpectedSnapshot).join(
                    Assignment, Assignment.id == ExpectedSnapshot.assignment_id
                ),
                actor,
            )
        )
        return any(
            asset["id"] == str(asset_id) and str(photo_id) in asset["photo_ids"]
            for snapshot in snapshots
            for asset in snapshot.assets
        )
