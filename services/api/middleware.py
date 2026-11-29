import logging
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .handlers.errors import error_response, log_failure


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


class RequestDiagnostics:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        request.state.request_id = str(uuid4())
        started = perf_counter()
        response_started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request.state.request_id
                headers["Cache-Control"] = "no-store"
                headers["X-Content-Type-Options"] = "nosniff"
                logging.getLogger("uvicorn.error").info(
                    "request_id=%s method=%s route=%s status=%d time_to_headers_ms=%.1f",
                    request.state.request_id,
                    request.method,
                    getattr(scope.get("route"), "path", "<unmatched>"),
                    message["status"],
                    (perf_counter() - started) * 1000,
                )
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception as exc:  # noqa: BLE001 - last boundary before the HTTP server
            log_failure(request, 500, exc)
            if response_started:
                raise RuntimeError(
                    f"Response interrupted, request_id={request.state.request_id}"
                ) from None
            response = error_response(
                request, 500, "Не удалось выполнить запрос. Повторите попытку позже."
            )
            await response(scope, receive, send_with_headers)


def register_middleware(app: FastAPI) -> None:
    app.add_middleware(RequestLimits)
    app.add_middleware(RequestDiagnostics)
