from fastapi import APIRouter, Request

from services.api.dependencies import Actor, Auth
from services.api.schemas import Health, Login, Token, User

router = APIRouter()


@router.post("/auth/login", operation_id="login")
def login(body: Login, request: Request, auth: Auth) -> Token:
    return auth.login(body, request.client.host if request.client else "unknown")


@router.get("/me", operation_id="getMe")
def me(actor: Actor) -> User:
    return actor


@router.get("/health", operation_id="health")
def health(_: Actor) -> Health:
    return Health()
