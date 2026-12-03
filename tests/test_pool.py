import asyncio
import os

import pytest
from pydantic import ValidationError
from sqlalchemy import event, text
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.pool import AsyncAdaptedQueuePool, NullPool, StaticPool

from rapidkit import Database, Settings, create_app
from rapidkit.cli import run_worker


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in os.environ:
        if name.startswith("RAPIDKIT_"):
            monkeypatch.delenv(name)


@pytest.fixture
def database_url(tmp_path):
    return f"sqlite+aiosqlite:///{(tmp_path / 'pool.db').as_posix()}"


def connection_events(database):
    counts = {"connect": 0, "close": 0}

    @event.listens_for(database.engine.sync_engine, "connect")
    def connected(connection, record):
        counts["connect"] += 1

    @event.listens_for(database.engine.sync_engine, "close")
    def closed(connection, record):
        counts["close"] += 1

    return counts


async def test_pool_limit_timeout_reuse_and_dispose(database_url):
    database = Database(database_url, pool_size=1, max_overflow=0, pool_timeout=0.03)
    counts = connection_events(database)
    assert counts["connect"] == 0  # Lazy creation, not preallocated at startup.
    try:
        async with database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
            assert database.engine.pool.checkedout() == 1
            with pytest.raises(PoolTimeoutError):
                async with database.engine.connect():
                    pytest.fail("Pool capacity was exceeded")
        async with database.engine.connect() as connection:
            assert (await connection.execute(text("SELECT 1"))).scalar_one() == 1
        assert counts["connect"] == 1
        assert database.engine.pool.checkedout() == 0
        assert "Pool size: 1" in database.pool_status()
    finally:
        await database.dispose()
    assert counts["close"] == 1


async def test_overflow_is_bounded_and_excess_connections_close(database_url):
    database = Database(database_url, pool_size=1, max_overflow=1, pool_timeout=0.03)
    counts = connection_events(database)
    try:
        async with database.engine.connect(), database.engine.connect():
            assert database.engine.pool.checkedout() == 2
            with pytest.raises(PoolTimeoutError):
                async with database.engine.connect():
                    pytest.fail("Overflow limit was exceeded")
        assert database.engine.pool.checkedin() == 1
        assert database.engine.pool.checkedout() == 0
        assert counts == {"connect": 2, "close": 1}
    finally:
        await database.dispose()


async def test_waiting_checkout_proceeds_when_connection_returns(database_url):
    database = Database(database_url, pool_size=1, max_overflow=0, pool_timeout=2)
    started = asyncio.Event()

    async def waiting_query():
        started.set()
        async with database.engine.connect() as connection:
            return (await connection.execute(text("SELECT 42"))).scalar_one()

    waiter = None
    try:
        async with database.engine.connect():
            waiter = asyncio.create_task(waiting_query())
            await started.wait()
            assert not waiter.done()
        assert await asyncio.wait_for(waiter, timeout=2) == 42
    finally:
        if waiter is not None and not waiter.done():
            waiter.cancel()
            await asyncio.gather(waiter, return_exceptions=True)
        await database.dispose()


async def test_failed_transaction_returns_clean_connection(database_url):
    database = Database(database_url, pool_size=1, max_overflow=0)
    counts = connection_events(database)
    try:
        async with database.transaction() as session:
            await session.exec(text("CREATE TABLE example (id INTEGER PRIMARY KEY)"))
        with pytest.raises(RuntimeError):
            async with database.transaction() as session:
                await session.exec(text("INSERT INTO example VALUES (1)"))
                raise RuntimeError("Rollback this transaction")
        assert database.engine.pool.checkedout() == 0
        async with database.session() as session:
            assert (await session.exec(text("SELECT COUNT(*) FROM example"))).scalar_one() == 0
        assert counts["connect"] == 1
    finally:
        await database.dispose()


async def test_pre_ping_replaces_closed_connection(database_url):
    database = Database(database_url, pool_size=1, max_overflow=0, pool_pre_ping=True)
    counts = connection_events(database)
    try:
        async with database.engine.connect() as connection:
            driver = (await connection.get_raw_connection()).driver_connection
        # Simulate a connection closed outside the pool (e.g. a server-side disconnect).
        await driver.close()
        async with database.engine.connect() as connection:
            assert (await connection.execute(text("SELECT 1"))).scalar_one() == 1
        assert counts["connect"] == 2
    finally:
        await database.dispose()


async def test_recycle_replaces_connection_on_checkout(database_url):
    database = Database(database_url, pool_size=1, pool_recycle=0)
    counts = connection_events(database)
    try:
        async with database.engine.connect():
            pass
        before = counts["connect"]
        async with database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        assert counts["connect"] > before
    finally:
        await database.dispose()


@pytest.mark.parametrize(
    "url",
    [
        "sqlite+aiosqlite:///:memory:",
        "sqlite+aiosqlite://",
        "sqlite+aiosqlite:///file:pool-memory?mode=memory&cache=shared&uri=true",
        "sqlite+aiosqlite:///file::memory:?cache=shared&uri=true",
    ],
)
async def test_memory_database_retains_data_without_recycling(url):
    database = Database(url, pool_recycle=0)
    counts = connection_events(database)
    try:
        assert isinstance(database.engine.pool, StaticPool)
        async with database.transaction() as session:
            await session.exec(text("CREATE TABLE memory_data (value INTEGER)"))
            await session.exec(text("INSERT INTO memory_data VALUES (42)"))
        async with database.session() as session:
            assert (await session.exec(text("SELECT value FROM memory_data"))).scalar_one() == 42
        assert counts["connect"] == 1
    finally:
        await database.dispose()


async def test_disabled_pool_opens_and_closes_each_connection(database_url):
    database = Database(database_url, pool_enabled=False)
    counts = connection_events(database)
    try:
        assert isinstance(database.engine.pool, NullPool)
        for _ in range(2):
            async with database.engine.connect():
                pass
        assert counts == {"connect": 2, "close": 2}
    finally:
        await database.dispose()


def test_memory_database_rejects_disabled_pool():
    with pytest.raises(ValueError, match="require pooling"):
        Database("sqlite+aiosqlite:///:memory:", pool_enabled=False)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"db_pool_size": 0},
        {"db_pool_max_overflow": -1},
        {"db_pool_timeout": 0},
        {"db_pool_timeout": float("inf")},
        {"db_pool_recycle": -2},
    ],
)
def test_invalid_pool_settings(kwargs):
    with pytest.raises(ValidationError):
        Settings(**kwargs)


async def test_api_reads_pool_settings_and_disposes_on_lifespan_error(database_url):
    settings = Settings(database_url=database_url, db_pool_size=2, db_pool_max_overflow=0)
    app = create_app(settings)
    database = app.state.database
    counts = connection_events(database)
    assert isinstance(database.engine.pool, AsyncAdaptedQueuePool)
    assert database.engine.pool.size() == 2
    with pytest.raises(RuntimeError, match="lifespan error"):
        async with app.router.lifespan_context(app):
            async with database.engine.connect():
                pass
            raise RuntimeError("lifespan error")
    assert counts == {"connect": 1, "close": 1}


async def test_worker_reads_pool_environment_settings(monkeypatch, database_url):
    from rapidkit import cli

    for key, value in {
        "DATABASE_URL": database_url,
        "DB_POOL_SIZE": "2",
        "DB_POOL_MAX_OVERFLOW": "0",
        "DB_POOL_TIMEOUT": "0.2",
        "DB_POOL_RECYCLE": "-1",
        "DB_POOL_PRE_PING": "false",
        "DB_POOL_USE_LIFO": "false",
    }.items():
        monkeypatch.setenv(f"RAPIDKIT_{key}", value)
    settings = Settings()
    assert not settings.db_pool_pre_ping and not settings.db_pool_use_lifo
    assert settings.db_pool_recycle == -1
    called = []

    async def run_once(worker):
        assert worker.database.engine.pool.size() == 2
        assert worker.database.engine.pool.timeout() == 0.2
        async with worker.database.engine.connect() as connection:
            assert (await connection.execute(text("SELECT 1"))).scalar_one() == 1
        called.append(True)
        return False

    monkeypatch.setattr(cli.Worker, "run_once", run_once)
    await run_worker("app.tasks:registry", once=True)
    assert called == [True]
