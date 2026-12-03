from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.main import create_application
from rapidkit import DataContext, Repository, Settings, create_app
from rapidkit.admin import AdminModule, register_admin_module
from rapidkit.auth import create_access_token
from rapidkit.tasks import Task
from rapidkit.users.models import Role, UserRole
from rapidkit.users.schemas import UserCreate
from rapidkit.users.service import create_user

SECRET = "admin-tests-only-secret-do-not-deploy-" * 2


@pytest.fixture
def settings():
    return Settings(
        auth_enabled=True,
        auth_secret_key=SECRET,
        users_enabled=True,
        permissions_enabled=True,
        ownership_enabled=True,
        admin_enabled=True,
    )


@pytest.fixture
async def accounts(database):
    async with database.transaction() as session:
        admin = await create_user(
            session, UserCreate(username="admin", password="test-password-12345"), superuser=True
        )
        reader = await create_user(
            session, UserCreate(username="reader", password="test-password-12345")
        )
        role = Role(name="reader", permissions=["products:read", "tasks:read"])
        session.add(role)
        await session.flush()
        session.add(UserRole(user_id=reader.id, role_id=role.id))
    return {"admin": admin, "reader": reader}


def auth(settings, user):
    return {
        "Authorization": "Bearer "
        + create_access_token(settings, user.id, claims={"ver": user.token_version})
    }


@pytest.fixture
async def client(database, settings, accounts):
    app = create_application(settings, database=database)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client


async def test_admin_is_disabled_by_default(database):
    app = create_application(Settings(_env_file=None), database=database)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for path in ("/admin", "/admin/", "/admin/api/modules", "/admin/assets/app.js"):
                assert (await client.get(path)).status_code == 404


async def test_login_shell_assets_security_headers_and_metadata_auth(client):
    for path in ("/admin", "/admin/"):
        response = await client.get(path)
        assert response.status_code == 200
        assert 'lang="zh-CN"' in response.text
        assert response.headers["cache-control"] == "no-store"
        assert "script-src 'self'" in response.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert SECRET not in response.text
    for path in ("app.js", "style.css", "theme.css", "core/api.js", "modules/users.js"):
        response = await client.get("/admin/assets/" + path)
        assert response.status_code == 200
        if path.endswith(".js"):
            assert "javascript" in response.headers["content-type"]
    assert (await client.get("/admin/assets/%2e%2e/config.py")).status_code == 404
    assert (await client.get("/admin/api/modules")).status_code == 401


async def test_module_visibility_and_actions_follow_server_permissions(client, settings, accounts):
    response = await client.get("/admin/api/modules", headers=auth(settings, accounts["reader"]))
    assert response.status_code == 200
    data = response.json()
    assert {module["key"] for module in data["modules"]} == {"products", "tasks"}
    product = next(module for module in data["modules"] if module["key"] == "products")
    assert not product["can_create"] and not product["can_edit"] and not product["can_delete"]
    assert data["features"]["ownership"] is True
    admin = (
        await client.get("/admin/api/modules", headers=auth(settings, accounts["admin"]))
    ).json()
    assert {module["key"] for module in admin["modules"]} == {
        "users",
        "roles",
        "permissions",
        "products",
        "orders",
        "tasks",
    }
    assert SECRET not in str(data) and "database_url" not in data
    assert (
        await client.post(
            "/users",
            headers=auth(settings, accounts["reader"]),
            json={"username": "forbidden", "password": "test-password-12345"},
        )
    ).status_code == 403


async def test_task_list_scopes_counts_and_status_filter(client, database, settings, accounts):
    for who, status in [("admin", "failed"), ("reader", "queued")]:
        async with database.transaction(
            context=DataContext(actor_id=accounts[who].id, ownership_enabled=True)
        ) as session:
            await Repository(Task, session).add({"name": "example", "status": status})
    headers = auth(settings, accounts["reader"])
    page = (await client.get("/tasks?limit=1", headers=headers)).json()
    assert page["total"] == 1 and page["items"][0]["owner_id"] == accounts["reader"].id
    assert (await client.get("/tasks?status=failed", headers=headers)).json()["total"] == 0
    assert (await client.get("/tasks?status=bad", headers=headers)).status_code == 422
    assert (await client.get("/tasks?limit=101", headers=headers)).status_code == 422


async def test_roles_module_absent_when_rbac_off(database, accounts):
    settings = Settings(
        auth_enabled=True, auth_secret_key=SECRET, users_enabled=True, admin_enabled=True
    )
    app = create_application(settings, database=database)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            manifest = (
                await client.get("/admin/api/modules", headers=auth(settings, accounts["admin"]))
            ).json()
            assert not {"roles", "permissions"} & {module["key"] for module in manifest["modules"]}


def test_optional_configuration_and_registry_validation():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, admin_enabled=True)
    for endpoint in ("https://example.com/users", "//example.com/users", "/users?token=x", "/"):
        with pytest.raises(ValidationError):
            AdminModule(key="example", title="Example", endpoint=endpoint)
    with pytest.raises(ValidationError):
        AdminModule(key="overview", title="Example", endpoint="/users")
    disabled = create_app(Settings(_env_file=None))
    with pytest.raises(ValueError, match="Enable admin_enabled"):
        register_admin_module(
            disabled, AdminModule(key="reports", title="Reports", endpoint="/reports")
        )


async def test_custom_module_registration_is_per_app_and_shell_escapes_title(database, settings):
    settings.app_name = "<script>alert(1)</script>"
    app = create_app(settings, database=database)
    module = AdminModule(key="reports", title="Reports", endpoint="/reports")
    register_admin_module(app, module)
    with pytest.raises(ValueError, match="Duplicate"):
        register_admin_module(app, module)
    other = create_app(settings)
    assert "reports" not in other.state.admin_modules
    await other.state.database.dispose()
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app, root_path="/api"), base_url="http://test"
        ) as client:
            response = await client.get("/admin")
            assert "&lt;script&gt;" in response.text and "<script>alert" not in response.text
            assert 'src="/api/admin/assets/app.js"' in response.text


def test_all_frontend_imports_resolve_within_packaged_static_directory():
    import re

    base = Path(__file__).resolve().parents[1] / "src/rapidkit/admin/static"
    for path in base.rglob("*.js"):
        for imported in re.findall(r"from\s+['\"]([^'\"]+)['\"]", path.read_text(encoding="utf-8")):
            target = (path.parent / imported).resolve()
            assert target.is_relative_to(base.resolve()) and target.is_file()
