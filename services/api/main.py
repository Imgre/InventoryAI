from contextlib import asynccontextmanager
from functools import partial

from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.assignment_service.src.api.assignment_router import (
    admin_router,
    scan_router,
)
from services.assignment_service.src.api.assignment_router import (
    router as assignment_router,
)
from services.assignment_service.src.service.assignment_service import AssignmentService
from services.auth_service.src.api.auth_router import router as auth_router
from services.auth_service.src.service.auth_service import AuthService
from services.capture_service.src.api.capture_router import router as capture_router
from services.capture_service.src.service.capture_service import CaptureService
from shared.config import Settings
from shared.storage import PhotoStorage

from .handlers.errors import register_error_handlers
from .middleware import register_middleware
from .uow import UnitOfWork


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = create_engine(
        settings.database_url, pool_pre_ping=True, hide_parameters=True
    )
    uow = partial(UnitOfWork, sessionmaker(engine, expire_on_commit=False))
    storage = PhotoStorage(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            storage.client.close()
            engine.dispose()

    app = FastAPI(
        title="Inventory Photoverification API",
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.auth = AuthService(uow, settings.jwt_private_key_file)
    app.state.assignments = AssignmentService(uow)
    app.state.captures = CaptureService(uow, storage)
    register_middleware(app)
    register_error_handlers(app)
    for router in (
        auth_router,
        assignment_router,
        scan_router,
        capture_router,
        admin_router,
    ):
        app.include_router(router, prefix="/api/v1")
    return app
