import os
import subprocess
import sys
from pathlib import Path

import pytest

from rapidkit import __version__
from rapidkit.cli import scaffold

ROOT = Path(__file__).resolve().parents[1]


def run(*args, cwd, env):
    result = subprocess.run(
        [sys.executable, "-m", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result


def test_real_migration_upgrade_check_downgrade(tmp_path):
    env = {
        **os.environ,
        "RAPIDKIT_DATABASE_URL": f"sqlite+aiosqlite:///{(tmp_path / 'migration.db').as_posix()}",
    }
    run("alembic", "upgrade", "head", cwd=ROOT, env=env)
    run("alembic", "check", cwd=ROOT, env=env)
    run("alembic", "downgrade", "base", cwd=ROOT, env=env)
    run("alembic", "upgrade", "head", cwd=ROOT, env=env)


@pytest.mark.parametrize("db_type", ["postgresql", "mysql"])
def test_network_database_offline_migration_sql(db_type):
    env = {
        **{
            key: value
            for key, value in os.environ.items()
            if not key.startswith("RAPIDKIT_DB") and key != "RAPIDKIT_DATABASE_URL"
        },
        "RAPIDKIT_DB_TYPE": db_type,
        "RAPIDKIT_DB_NAME": "app",
        "RAPIDKIT_DB_USERNAME": "app",
    }
    result = run("alembic", "upgrade", "head", "--sql", cwd=ROOT, env=env)
    assert "CREATE TABLE rapidkit_tasks" in result.stdout
    assert "VARCHAR(32)" in result.stdout


def test_model_mysql_ddl_compiles():
    from sqlalchemy.dialects import mysql
    from sqlalchemy.schema import CreateTable
    from sqlmodel import SQLModel

    for table in SQLModel.metadata.sorted_tables:
        assert "CREATE TABLE" in str(CreateTable(table).compile(dialect=mysql.dialect()))


def test_audit_migration_preserves_existing_orders_and_receipts(tmp_path):
    import sqlite3

    path = tmp_path / "existing.db"
    env = {**os.environ, "RAPIDKIT_DATABASE_URL": f"sqlite+aiosqlite:///{path.as_posix()}"}
    run("alembic", "upgrade", "0002", cwd=ROOT, env=env)
    with sqlite3.connect(path) as connection:
        connection.execute("INSERT INTO products VALUES (1, 'Existing', 100, 5)")
        connection.execute(
            "INSERT INTO rapidkit_tasks "
            "(id, name, payload, status, attempts, max_attempts, available_at, created_at) "
            "VALUES ('task', 'orders.receipt', '{}', 'queued', 0, 3, 1, 1)"
        )
        connection.execute("INSERT INTO orders VALUES (1, 1, 2, 200, 'task')")
        connection.execute("INSERT INTO receipts VALUES (1, 'Existing receipt')")
    run("alembic", "upgrade", "head", cwd=ROOT, env=env)
    run("alembic", "check", cwd=ROOT, env=env)
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT name, stock FROM products").fetchone() == ("Existing", 5)
        assert connection.execute(
            "SELECT total_cents, owner_id, created_by FROM orders"
        ).fetchone() == (200, None, None)
        assert connection.execute(
            "SELECT created_at IS NOT NULL, updated_at IS NOT NULL FROM receipts"
        ).fetchone() == (1, 1)
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()
    run("alembic", "downgrade", "0002", cwd=ROOT, env=env)
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT message FROM receipts").fetchone() == (
            "Existing receipt",
        )
        assert connection.execute("SELECT total_cents FROM orders").fetchone() == (200,)
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()


def test_generated_project_migrates_and_runs_worker(tmp_path):
    target = tmp_path / "new-project"
    scaffold(target)
    (target / "app/models.py").write_text(
        "from rapidkit import OwnedModel\nfrom sqlmodel import Field\n"
        "class Document(OwnedModel, table=True):\n    title: str = Field(max_length=80)\n",
        encoding="utf-8",
    )
    assert (target / "app/main.py").is_file()
    assert f"rapidkit-orm>={__version__}" in (target / "pyproject.toml").read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        scaffold(target)
    env = {
        **{
            key: value
            for key, value in os.environ.items()
            if not key.startswith("RAPIDKIT_DB") and key != "RAPIDKIT_DATABASE_URL"
        },
        "RAPIDKIT_DB_TYPE": "sqlite",
        "RAPIDKIT_DB_NAME": (tmp_path / "generated.db").as_posix(),
    }
    run("alembic", "revision", "--autogenerate", "-m", "initial", cwd=target, env=env)
    run("alembic", "upgrade", "head", cwd=target, env=env)
    run("alembic", "check", cwd=target, env=env)
    result = subprocess.run(
        [sys.executable, "-c", "from rapidkit.cli import main; main()", "worker", "--once"],
        cwd=target,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "handled=False" in result.stderr
    run("compileall", "-q", "app", cwd=target, env=env)
