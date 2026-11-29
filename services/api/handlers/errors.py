import logging
from traceback import walk_tb

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException

from shared.errors import ERROR_CODES, ApiError

logger = logging.getLogger("uvicorn.error")


def log_failure(request: Request, status: int, exc: Exception) -> None:
    # Keep call sites and chained causes, including database/storage failures.
    # Exception messages and frame locals may contain credentials or SQL parameters.
    stack = []
    cause: BaseException | None = exc
    seen: set[int] = set()
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        stack.append(type(cause).__name__)
        for frame, line in walk_tb(cause.__traceback__):
            stack.append(
                f'  File "{frame.f_code.co_filename}", line {line}, in {frame.f_code.co_name}'
            )
        cause = cause.__cause__ or (
            None if cause.__suppress_context__ else cause.__context__
        )
    logger.error(
        "request_id=%s method=%s route=%s status=%d\nTraceback:\n%s",
        request.state.request_id,
        request.method,
        getattr(request.scope.get("route"), "path", "<unmatched>"),
        status,
        "\n".join(stack),
    )


def error_response(
    request: Request,
    status: int,
    message: str,
    *,
    retry_after: int | None = None,
    fields: list[str] | None = None,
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
                "details": {
                    "request_id": request.state.request_id,
                    **({"fields": fields} if fields else {}),
                },
            }
        },
        status_code=status,
        headers=headers,
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError):
        if exc.status >= 500 and exc.retry_after is None:
            log_failure(request, exc.status, exc)
            return error_response(
                request,
                exc.status,
                "Сервис временно недоступен. Повторите попытку позже.",
            )
        return error_response(
            request,
            exc.status,
            str(exc),
            retry_after=exc.retry_after,
            fields=exc.fields,
        )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        messages = {
            400: "Не удалось прочитать запрос.",
            404: "Ресурс не найден.",
            405: "Метод запроса не поддерживается.",
        }
        if exc.status_code >= 500:
            log_failure(request, exc.status_code, exc)
        response = error_response(
            request,
            exc.status_code,
            messages.get(exc.status_code, "Не удалось выполнить запрос."),
        )
        response.headers.update(exc.headers or {})
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        fields = sorted(
            {
                ".".join(str(part) for part in error["loc"][1:])
                for error in exc.errors()
                if len(error["loc"]) > 1
                and error["type"] not in ("extra_forbidden", "json_invalid")
            }
        )
        return error_response(request, 422, "Проверьте данные запроса.", fields=fields)

    @app.exception_handler(OperationalError)
    async def operational_error(request: Request, exc: OperationalError):
        log_failure(request, 503, exc)
        return error_response(
            request, 503, "Сервис временно недоступен. Повторите попытку позже."
        )
