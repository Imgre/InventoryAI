from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from shared.time import utc_now

from .base import Base, Identified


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
    version: Mapped[int] = mapped_column(default=1, server_default="1")


class AssetMovement(Identified, Base):
    __tablename__ = "asset_movements"

    asset_id: Mapped[UUID] = mapped_column(ForeignKey("assets.id"), index=True)
    from_room_id: Mapped[UUID] = mapped_column(ForeignKey("rooms.id"))
    to_room_id: Mapped[UUID] = mapped_column(ForeignKey("rooms.id"))
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    created_at_server: Mapped[datetime] = mapped_column(default=utc_now)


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
