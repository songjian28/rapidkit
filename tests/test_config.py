import os

import pytest
from pydantic import ValidationError
from sqlalchemy import make_url

from rapidkit import Database, Settings


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in os.environ:
        if name.startswith("RAPIDKIT_"):
            monkeypatch.delenv(name)


def test_default_sqlite_and_password_redaction():
    settings = Settings()
    assert settings.database_url == "sqlite+aiosqlite:///./rapidkit.db"
    settings = Settings(
        db_type="postgres", db_name="app", db_username="user", db_password="secret-password"
    )
    assert "secret-password" not in repr(settings)
    assert "database_url" not in settings.model_dump()
    assert "secret-password" not in settings.model_dump_json()


@pytest.mark.parametrize(
    "db_type,driver,port",
    [
        ("postgresql", "postgresql+asyncpg", 5432),
        (" POSTGRES ", "postgresql+asyncpg", 5432),
        ("MySQL", "mysql+aiomysql", 3306),
    ],
)
def test_network_database_defaults(db_type, driver, port):
    url = make_url(Settings(db_type=db_type, db_name="example", db_username="app").database_url)
    assert url.drivername == driver
    assert url.host == "localhost" and url.port == port
    assert url.database == "example" and url.username == "app"
    assert url.password is None


@pytest.mark.parametrize("db_type", ["postgresql", "mysql"])
def test_credentials_query_ipv6_and_custom_port(db_type):
    settings = Settings(
        db_type=db_type,
        db_host="::1",
        db_port=15432,
        db_name="example",
        db_username="user@team:/%",
        db_password="p@ss:/?#%+ 空格",
        db_query={"option": "value with @/?&", "repeated": ["a", "b"]},
    )
    url = make_url(settings.database_url)
    assert url.host == "::1" and url.port == 15432
    assert url.username == "user@team:/%"
    assert url.password == "p@ss:/?#%+ 空格"
    assert url.query["option"] == "value with @/?&"
    assert url.query["repeated"] == ("a", "b")


def test_explicit_url_takes_priority():
    override = "sqlite+aiosqlite:///:memory:"
    settings = Settings(database_url=override, db_type="postgresql")
    assert settings.database_url == override
    assert Settings(database_url="  ", db_name=":memory:").database_url == override


@pytest.mark.parametrize("name", [":memory:", "./data/app.db", "C:/data/app.db"])
def test_sqlite_paths(name):
    assert make_url(Settings(db_name=name).database_url).database == name


@pytest.mark.parametrize(
    "kwargs",
    [
        {"db_type": "oracle"},
        {"db_port": 0},
        {"db_port": 65536},
        {"db_type": "postgresql"},
        {"db_type": "mysql", "db_name": "app"},
        {"db_type": "postgresql", "db_name": " ", "db_username": "user"},
    ],
)
def test_invalid_database_configuration(kwargs):
    with pytest.raises(ValidationError):
        Settings(**kwargs)


def test_env_fields_and_json_query(monkeypatch):
    for key, value in {
        "DB_TYPE": "mysql",
        "DB_HOST": "db.internal",
        "DB_PORT": "3307",
        "DB_NAME": "app",
        "DB_USERNAME": "app_user",
        "DB_PASSWORD": "p@ss%/#",
        "DB_QUERY": '{"charset":"utf8mb4"}',
    }.items():
        monkeypatch.setenv(f"RAPIDKIT_{key}", value)
    url = make_url(Settings().database_url)
    assert url.host == "db.internal" and url.port == 3307
    assert url.database == "app" and url.username == "app_user"
    assert url.password == "p@ss%/#" and url.query["charset"] == "utf8mb4"


def test_dotenv_database_fields(tmp_path):
    (tmp_path / ".env").write_text(
        "RAPIDKIT_DB_TYPE=postgres\nRAPIDKIT_DB_NAME=my_app\n"
        "RAPIDKIT_DB_USERNAME=app\nRAPIDKIT_DB_PASSWORD='p@ss:/word#123'\n",
        encoding="utf-8",
    )
    url = make_url(Settings().database_url)
    assert url.drivername == "postgresql+asyncpg"
    assert url.password == "p@ss:/word#123"


async def test_generated_url_connects_to_sqlite():
    from sqlalchemy import text

    database = Database(Settings(db_name=":memory:").database_url)
    try:
        async with database.session() as session:
            assert (await session.exec(text("SELECT 1"))).scalar_one() == 1
    finally:
        await database.dispose()
