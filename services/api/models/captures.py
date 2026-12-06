from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from shared.time import utc_now

from .base import Base, Identified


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
    phash: Mapped[str | None]
    uniqueness: Mapped[str | None]
    captured_at_client: Mapped[datetime | None]
    received_at_server: Mapped[datetime] = mapped_column(default=utc_now)
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]
    accuracy_m: Mapped[float | None]
    status: Mapped[str] = mapped_column(default="queued")
