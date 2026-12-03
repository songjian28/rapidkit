"""Shared Alembic environment. Import application models before calling run()."""

import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from sqlmodel import SQLModel

from rapidkit.config import Settings
from rapidkit.models import UTCDateTime
from rapidkit.tasks import Task  # noqa: F401 - register the queue table
from rapidkit.users import models  # noqa: F401 - register optional feature tables


def run() -> None:
    url = Settings().database_url

    def render_item(kind, value, autogen_context):
        if kind == "type" and isinstance(value, UTCDateTime):
            return "sa.DateTime(timezone=True)"
        return False

    def configure(connection):
        context.configure(
            connection=connection,
            target_metadata=SQLModel.metadata,
            compare_type=True,
            render_as_batch=connection.dialect.name == "sqlite",
            render_item=render_item,
        )
        with context.begin_transaction():
            context.run_migrations()

    async def online():
        # A short-lived migration process does not retain idle pooled connections.
        engine = create_async_engine(url, poolclass=NullPool)
        try:
            async with engine.connect() as connection:
                await connection.run_sync(configure)
        finally:
            await engine.dispose()

    if context.is_offline_mode():
        context.configure(
            url=url,
            target_metadata=SQLModel.metadata,
            literal_binds=True,
            dialect_opts={"paramstyle": "named"},
            render_item=render_item,
        )
        with context.begin_transaction():
            context.run_migrations()
    else:
        asyncio.run(online())
