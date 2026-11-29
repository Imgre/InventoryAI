from collections.abc import Callable
from typing import Self

from sqlalchemy.orm import Session, sessionmaker

from .repositories.assignments import AssignmentRepository
from .repositories.captures import CaptureRepository
from .repositories.registry import RegistryRepository


class UnitOfWork:
    def __init__(self, sessions: sessionmaker[Session]):
        self.sessions = sessions

    def __enter__(self) -> Self:
        self.session = self.sessions()
        self.assignments = AssignmentRepository(self.session)
        self.captures = CaptureRepository(self.session)
        self.registry = RegistryRepository(self.session)
        return self

    def commit(self) -> None:
        self.session.commit()

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.session.close()  # Rolls back any transaction left uncommitted.


UoWFactory = Callable[[], UnitOfWork]
