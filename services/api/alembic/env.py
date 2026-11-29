from alembic import context
from sqlalchemy import create_engine, pool

from services.api.inventory_api import models  # noqa: F401 - register all ORM models
from services.api.inventory_api.db import Base, UTCDateTime
from shared.config import database_url


def render_item(type_, obj, autogen_context):
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def run_online(connection):
    context.configure(
        connection=connection, target_metadata=Base.metadata, render_item=render_item
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(
        url=database_url(), target_metadata=Base.metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()
elif connection := context.config.attributes.get("connection"):
    run_online(connection)
else:
    engine = create_engine(database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        run_online(connection)
    engine.dispose()
