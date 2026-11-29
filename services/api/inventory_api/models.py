from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from shared.time import utc_now

from .db import Base


class Identified:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)


class User(Identified, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('admin', 'inspector', 'reviewer')", name="ck_users_role"
        ),
    )

    username: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    role: Mapped[str]
    is_active: Mapped[bool] = mapped_column(default=True)


class Building(Identified, Base):
    __tablename__ = "buildings"

    address: Mapped[str]
    name: Mapped[str]


class Room(Identified, Base):
    __tablename__ = "rooms"
    __table_args__ = (UniqueConstraint("building_id", "code"),)

    building_id: Mapped[UUID] = mapped_column(ForeignKey("buildings.id"))
    floor: Mapped[int]
    code: Mapped[str]
    name: Mapped[str]


class Asset(Identified, Base):
    __tablename__ = "assets"

    inventory_number: Mapped[str] = mapped_column(unique=True)
    category: Mapped[str]
    name: Mapped[str]
    model: Mapped[str | None]
    serial_number: Mapped[str | None]
    room_id: Mapped[UUID] = mapped_column(ForeignKey("rooms.id"), index=True)
    status: Mapped[str]


class AssetPhoto(Identified, Base):
    __tablename__ = "asset_photos"

    asset_id: Mapped[UUID] = mapped_column(ForeignKey("assets.id"), index=True)
    storage_key: Mapped[str] = mapped_column(unique=True)
    sha256: Mapped[str]
    captured_at: Mapped[datetime | None]


class LowValueGroup(Identified, Base):
    __tablename__ = "low_value_groups"
    __table_args__ = (
        CheckConstraint("expected_quantity >= 0", name="ck_groups_quantity"),
    )

    room_id: Mapped[UUID] = mapped_column(ForeignKey("rooms.id"), index=True)
    category: Mapped[str]
    name: Mapped[str]
    expected_quantity: Mapped[int]
    unit: Mapped[str]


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


class Capture(Identified, Base):
    __tablename__ = "captures"
    __table_args__ = (
        UniqueConstraint("user_id", "client_capture_id"),
        CheckConstraint(
            "status IN ('queued', 'processing', 'completed', 'failed')",
            name="ck_captures_status",
        ),
    )

    client_capture_id: Mapped[UUID]
    assignment_id: Mapped[UUID] = mapped_column(
        ForeignKey("assignments.id"), index=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    storage_key: Mapped[str] = mapped_column(unique=True)
    sha256: Mapped[str]
    captured_at_client: Mapped[datetime | None]
    received_at_server: Mapped[datetime] = mapped_column(default=utc_now)
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]
    accuracy_m: Mapped[float | None]
    status: Mapped[str] = mapped_column(default="queued")


class AuditEvent(Identified, Base):
    __tablename__ = "audit_events"

    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    event_type: Mapped[str]
    entity_id: Mapped[UUID] = mapped_column(ForeignKey("assignments.id"), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at_server: Mapped[datetime] = mapped_column(default=utc_now)
