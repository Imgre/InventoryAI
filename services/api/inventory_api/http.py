from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException

from shared.errors import ERROR_CODES, ApiError


class RequestLimits:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"] == "/api/v1/captures"
        ):
            await self.app(scope, receive, send)
            return
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > 16 * 1024:
                raise HTTPException(400, "Request body exceeds 16 KiB")
            return message

        await self.app(scope, limited_receive, send)


def error_response(
    status: int, message: str, *, retry_after: int | None = None
) -> JSONResponse:
    headers = {}
    if status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    return JSONResponse(
        {
            "error": {
                "code": ERROR_CODES.get(status, "BAD_REQUEST"),
                "message": message,
                "details": {},
            }
        },
        status_code=status,
        headers=headers,
    )


def configure_http(app: FastAPI) -> None:
    app.add_middleware(RequestLimits)

    @app.middleware("http")
    async def safe_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError):
        return error_response(exc.status, str(exc), retry_after=exc.retry_after)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        response = error_response(exc.status_code, str(exc.detail))
        response.headers.update(exc.headers or {})
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        return error_response(422, "Invalid request fields")

    @app.exception_handler(OperationalError)
    async def operational_error(_: Request, exc: OperationalError):
        return error_response(503, "Database is unavailable")

    @app.exception_handler(Exception)
    async def server_error(_: Request, exc: Exception):
        return error_response(500, "Unexpected server error")
