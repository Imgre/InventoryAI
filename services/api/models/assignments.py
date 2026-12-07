from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from shared.time import utc_now

from .base import Base, Identified


class Campaign(Identified, Base):
    __tablename__ = "campaigns"

    name: Mapped[str]
    status: Mapped[str]
    starts_at: Mapped[datetime]


class Assignment(Identified, Base):
    __tablename__ = "assignments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('assigned', 'in_progress', 'submitted', 'reviewed')",
            name="ck_assignments_status",
        ),
    )

    campaign_id: Mapped[UUID] = mapped_column(ForeignKey("campaigns.id"))
    room_id: Mapped[UUID] = mapped_column(ForeignKey("rooms.id"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    room_label: Mapped[str]
    status: Mapped[str] = mapped_column(default="assigned")


class ExpectedSnapshot(Base):
    __tablename__ = "expected_snapshots"

    assignment_id: Mapped[UUID] = mapped_column(
        ForeignKey("assignments.id"), primary_key=True
    )
    snapshot_version: Mapped[int] = mapped_column(default=1)
    assets: Mapped[list] = mapped_column(JSON)
    low_value_groups: Mapped[list] = mapped_column(JSON)
    challenge_code: Mapped[str] = mapped_column(unique=True)
    challenge_issued_at: Mapped[datetime]
    challenge_valid_from: Mapped[datetime]
    challenge_valid_until: Mapped[datetime]


class AuditEvent(Identified, Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        UniqueConstraint("actor_id", "client_event_id", name="uq_audit_actor_client"),
    )

    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    client_event_id: Mapped[UUID | None]
    event_type: Mapped[str]
    entity_id: Mapped[UUID] = mapped_column(ForeignKey("assignments.id"), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at_server: Mapped[datetime] = mapped_column(default=utc_now)
