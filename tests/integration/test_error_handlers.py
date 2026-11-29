import logging
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from services.api.handlers.errors import register_error_handlers
from services.api.middleware import register_middleware
from services.api.schemas import Login
from shared.errors import ApiError


@pytest.fixture
def client():
    app = FastAPI()
    register_middleware(app)
    register_error_handlers(app)

    @app.post("/login")
    def login(body: Login):
        raise ApiError(401, "Неверный логин или пароль.")

    @app.get("/failure/{kind}")
    def failure(kind: str):
        try:
            raise ValueError("private-test-value")
        except ValueError as exc:
            if kind == "storage":
                raise ApiError(503, "private-test-value") from exc
            if kind == "database":
                raise OperationalError("private-test-value", {}, exc) from exc
            raise RuntimeError("private-test-value") from exc

    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.parametrize(
    ("kind", "status"), [("storage", 503), ("database", 503), ("unexpected", 500)]
)
def test_server_fault_is_traceable_and_redacted(client, caplog, kind, status):
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    response = client.get(f"/failure/{kind}?q=private-test-value")
    assert response.status_code == status
    error = response.json()["error"]
    request_id = response.headers["X-Request-ID"]
    assert str(UUID(request_id)) == error["details"]["request_id"]
    assert "Повторите" in error["message"]
    assert "Traceback" not in response.text
    assert "private-test-value" not in response.text
    server_log = "\n".join(
        r.getMessage() for r in caplog.records if r.name == "uvicorn.error"
    )
    assert request_id in server_log and "route=/failure/{kind}" in server_log
    assert (
        "Traceback" in server_log
        and "ValueError" in server_log
        and "in failure" in server_log
    )
    assert "private-test-value" not in server_log


def test_validation_and_login_errors(client):
    invalid = client.post("/login", json={"password": "private-test-value"})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["details"]["fields"] == ["username"]
    assert "private-test-value" not in invalid.text
    denied = client.post(
        "/login", json={"username": "demo", "password": "private-test-value"}
    )
    assert denied.status_code == 401
    assert denied.headers["WWW-Authenticate"] == "Bearer"
    assert denied.headers["X-Request-ID"] != invalid.headers["X-Request-ID"]
