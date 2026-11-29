from contextlib import asynccontextmanager
from functools import partial

from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from shared.config import Settings
from shared.storage import PhotoStorage

from .controllers import assignments, auth, captures
from .handlers.errors import register_error_handlers
from .middleware import register_middleware
from .services.assignments import AssignmentService
from .services.auth import AuthService
from .services.captures import CaptureService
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
    for router in (auth.router, assignments.router, captures.router):
        app.include_router(router, prefix="/api/v1")
    return app
