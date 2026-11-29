from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from shared.errors import ApiError

from ..schemas import User
from ..services.assignments import AssignmentService
from ..services.auth import AuthService
from ..services.captures import CaptureService

bearer = HTTPBearer(auto_error=False)


def auth_service(request: Request) -> AuthService:
    return request.app.state.auth


def assignment_service(request: Request) -> AssignmentService:
    return request.app.state.assignments


def capture_service(request: Request) -> CaptureService:
    return request.app.state.captures


Auth = Annotated[AuthService, Depends(auth_service)]
Assignments = Annotated[AssignmentService, Depends(assignment_service)]
Captures = Annotated[CaptureService, Depends(capture_service)]


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    auth: Auth,
) -> User:
    if credentials is None:
        raise ApiError(401, "Войдите, чтобы продолжить.")
    return auth.authenticate(credentials.credentials)


Actor = Annotated[User, Depends(current_user)]
