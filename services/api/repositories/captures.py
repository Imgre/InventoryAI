from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Capture


class CaptureRepository:
    def __init__(self, session: Session):
        self.session = session

    def get(self, id: UUID) -> Capture | None:
        return self.session.get(Capture, id)

    def by_client_id(self, user_id: UUID, client_capture_id: UUID) -> Capture | None:
        return self.session.scalar(
            select(Capture).where(
                Capture.user_id == user_id,
                Capture.client_capture_id == client_capture_id,
            )
        )

    def add(self, capture: Capture) -> None:
        # Reserve the client ID in PostgreSQL before writing the object.
        self.session.add(capture)
        self.session.flush()

    def hashes(self, assignment_id: UUID) -> list[tuple[str, str | None]]:
        return [
            (sha256, phash)
            for sha256, phash in self.session.execute(
                select(Capture.sha256, Capture.phash).where(
                    Capture.assignment_id == assignment_id
                )
            )
        ]
