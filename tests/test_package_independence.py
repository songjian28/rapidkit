"""Keep the reusable distribution independent of the example application."""

import ast
from pathlib import Path
import subprocess
import sys
import textwrap
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from rapidkit.admin import AdminDetailAction, AdminModule
from rapidkit.admin.registry import visible_modules

CORE = Path(__file__).resolve().parents[1] / "src/rapidkit"


def test_core_never_imports_example_app():
    for path in CORE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                names = [node.module]
            assert not any(name == "app" or name.startswith("app.") for name in names), path


def test_core_starts_without_example_package(tmp_path):
    script = textwrap.dedent("""
        import asyncio
        import importlib.abc
        import sys

        class BlockExample(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path=None, target=None):
                if fullname == "app" or fullname.startswith("app."):
                    raise AssertionError("Core imported example: " + fullname)

        sys.meta_path.insert(0, BlockExample())
        sys.path.insert(0, sys.argv[1])
        from httpx import ASGITransport, AsyncClient
        from sqlmodel import SQLModel
        from rapidkit import Database, Settings, create_app
        from rapidkit.auth import create_access_token
        from rapidkit.users.schemas import UserCreate
        from rapidkit.users.service import create_user
        import rapidkit.cli
        import rapidkit.migrations
        import rapidkit.tasks

        async def main():
            settings = Settings(
                _env_file=None, database_url="sqlite+aiosqlite:///:memory:",
                auth_enabled=True, auth_secret_key="standalone-test-only-" * 4,
                users_enabled=True, permissions_enabled=True, admin_enabled=True,
            )
            database = Database.from_settings(settings)
            application = create_app(settings, database=database)
            assert not {"products", "orders", "receipts"} & set(SQLModel.metadata.tables)
            async with database.engine.begin() as connection:
                await connection.run_sync(SQLModel.metadata.create_all)
            async with database.transaction() as session:
                user = await create_user(session, UserCreate(
                    username="admin", password="standalone-test-password"
                ), superuser=True)
            token = create_access_token(settings, user.id, claims={"ver": user.token_version})
            async with application.router.lifespan_context(application):
                async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as client:
                    assert (await client.get("/health/ready")).status_code == 200
                    assert (await client.get("/admin")).status_code == 200
                    response = await client.get("/admin/api/modules", headers={"Authorization": "Bearer " + token})
                    assert response.status_code == 200, response.text
                    assert {m["key"] for m in response.json()["modules"]} == {"users", "roles", "permissions"}
            assert not any(name == "app" or name.startswith("app.") for name in sys.modules)

        asyncio.run(main())
    """)
    result = subprocess.run(
        [sys.executable, "-I", "-c", script, str(CORE.parent)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_detail_actions_are_configured_and_filtered_by_permission():
    module = AdminModule(
        key="documents",
        title="Documents",
        endpoint="/documents",
        detail_actions=[
            {
                "label": "Summary",
                "path": "/documents/{id}/summary",
                "permission": "documents:summary",
            },
            {"label": "Info", "path": "/documents/{id}"},
        ],
    )
    app = SimpleNamespace(
        state=SimpleNamespace(
            settings=SimpleNamespace(permissions_enabled=True), admin_modules={"documents": module}
        )
    )
    user = SimpleNamespace(is_superuser=False, permissions=[])
    assert [a["label"] for a in visible_modules(app, user)[0]["detail_actions"]] == ["Info"]
    user.permissions = ["documents:summary"]
    assert len(visible_modules(app, user)[0]["detail_actions"]) == 2
    assert len(module.detail_actions) == 2


@pytest.mark.parametrize(
    "path", ["https://example.com/x", "//example.com/x", "/x?token=y", "/{secret}", "/x\\y"]
)
def test_detail_actions_reject_nonlocal_or_unknown_templates(path):
    with pytest.raises(ValidationError):
        AdminDetailAction(label="View", path=path)
