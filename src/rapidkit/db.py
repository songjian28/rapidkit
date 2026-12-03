from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy import URL, event, make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import AsyncAdaptedQueuePool, NullPool, StaticPool
from sqlmodel.ext.asyncio.session import AsyncSession

from rapidkit.config import Settings
from rapidkit.ownership import CONTEXT_KEY, DataContext, ManagedSession
from rapidkit.repository import Repository as Repository


class Database:
    def __init__(
        self,
        url: str | URL,
        *,
        echo: bool = False,
        pool_enabled: bool = True,
        pool_size: int = 5,
        max_overflow: int = 10,
        pool_timeout: float = 30,
        pool_recycle: int = 1800,
        pool_pre_ping: bool = True,
        pool_use_lifo: bool = True,
        ownership_enabled: bool = False,
    ):
        if pool_size < 1 or max_overflow < 0 or not 0 < pool_timeout < float("inf"):
            raise ValueError(
                "pool_size >= 1, max_overflow >= 0 and finite pool_timeout > 0 required"
            )
        if pool_recycle < -1:
            raise ValueError("pool_recycle must be >= -1 (-1 disables recycling)")
        parsed_url = make_url(url)
        memory_sqlite = parsed_url.get_backend_name() == "sqlite" and (
            parsed_url.database in (None, "", ":memory:")
            or parsed_url.query.get("mode") == "memory"
            or parsed_url.database.startswith("file::memory:")
        )
        options = {"echo": echo}
        if memory_sqlite:
            if not pool_enabled:
                raise ValueError("SQLite in-memory databases require pooling to retain their data")
            # Reconnecting would lose a private in-memory database. Preserve one connection
            # and do not apply recycle/pre-ping or queue-only options to StaticPool.
            options["poolclass"] = StaticPool
        elif not pool_enabled:
            options["poolclass"] = NullPool
        else:
            options.update(
                poolclass=AsyncAdaptedQueuePool,
                pool_size=pool_size,
                max_overflow=max_overflow,
                pool_timeout=pool_timeout,
                pool_recycle=pool_recycle,
                pool_pre_ping=pool_pre_ping,
                pool_use_lifo=pool_use_lifo,
            )
        self.engine = create_async_engine(parsed_url, **options)
        self.default_data_context = DataContext(ownership_enabled=ownership_enabled)
        self.sessions = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            sync_session_class=ManagedSession,
            expire_on_commit=False,
            info={CONTEXT_KEY: self.default_data_context},
        )
        if self.engine.dialect.name == "sqlite":

            @event.listens_for(self.engine.sync_engine, "connect")
            def configure_sqlite(connection, _):
                cursor = connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=5000")
                cursor.close()

    @classmethod
    def from_settings(cls, settings: Settings) -> "Database":
        return cls(
            settings.database_url,
            echo=settings.sql_echo,
            pool_enabled=settings.db_pool_enabled,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_pool_max_overflow,
            pool_timeout=settings.db_pool_timeout,
            pool_recycle=settings.db_pool_recycle,
            pool_pre_ping=settings.db_pool_pre_ping,
            pool_use_lifo=settings.db_pool_use_lifo,
            ownership_enabled=settings.ownership_enabled,
        )

    def pool_status(self) -> str:
        """Return SQLAlchemy's pool summary without connection credentials."""
        return self.engine.pool.status()

    @asynccontextmanager
    async def session(
        self, *, context: DataContext | None = None
    ) -> AsyncGenerator[AsyncSession, None]:
        """Uncommitted work is rolled back when the session closes."""
        async with self.sessions(
            info={CONTEXT_KEY: context or self.default_data_context}
        ) as session:
            yield session

    @asynccontextmanager
    async def transaction(
        self, *, context: DataContext | None = None
    ) -> AsyncGenerator[AsyncSession, None]:
        """Own a fresh session and a single business transaction."""
        async with (
            self.sessions(info={CONTEXT_KEY: context or self.default_data_context}) as session,
            session.begin(),
        ):
            yield session

    async def dispose(self) -> None:
        await self.engine.dispose()
