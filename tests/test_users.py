import os

import pytest
from fastapi import APIRouter, Depends
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.main import create_application
from rapidkit import Settings
from rapidkit.auth import create_access_token, public_endpoint
from rapidkit.permissions import permissions, require_permissions
from rapidkit.users.models import User
from rapidkit.users.schemas import UserCreate
from rapidkit.users.service import create_user

PASSWORD = "test-password-12345"
NEW_PASSWORD = "changed-password-12345"
SECRET = "users-tests-only-secret-not-for-deployment-" * 2


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in os.environ:
        if name.startswith("RAPIDKIT_"):
            monkeypatch.delenv(name)


@pytest.fixture
def settings():
    return Settings(
        auth_enabled=True,
        auth_secret_key=SECRET,
        users_enabled=True,
        permissions_enabled=True,
        db_pool_size=1,
        db_pool_max_overflow=0,
    )


@pytest.fixture
async def accounts(database, settings):
    async with database.transaction() as session:
        admin = await create_user(
            session, UserCreate(username="admin", password=PASSWORD), superuser=True
        )
        member = await create_user(session, UserCreate(username="member", password=PASSWORD))
    return {"admin": admin, "member": member}


@pytest.fixture
async def client(database, settings, accounts):
    app = create_application(settings, database=database)
    router = APIRouter(prefix="/nested")

    @router.get("/decorated")
    @permissions("products:read", "orders:read")
    async def decorated():
        return {"ok": True}

    @router.get("/dependency", dependencies=[Depends(require_permissions("products:read"))])
    async def dependency():
        return {"ok": True}

    app.include_router(router, prefix="/v1")
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client


def headers(settings, account, **extra):
    token = create_access_token(
        settings, account.id, claims={"ver": account.token_version, **extra}
    )
    return {"Authorization": f"Bearer {token}"}


async def login(client, username="member", password=PASSWORD):
    response = await client.post("/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


async def grant(client, admin_headers, user_id, codes):
    role = await client.post(
        "/roles", headers=admin_headers, json={"name": "reader", "permissions": codes}
    )
    assert role.status_code == 201, role.text
    response = await client.put(
        f"/users/{user_id}/roles", headers=admin_headers, json={"role_ids": [role.json()["id"]]}
    )
    assert response.status_code == 200, response.text
    return role.json()


async def test_login_user_profile_hash_and_bad_passwords(client, accounts, database):
    member = accounts["member"]
    response = await client.post("/auth/login", json={"username": " MEMBER ", "password": PASSWORD})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json()["token_type"] == "bearer"
    auth = {"Authorization": "Bearer " + response.json()["access_token"]}
    profile = (await client.get("/users/me", headers=auth)).json()
    assert profile["id"] == member.id and profile["username"] == "member"
    assert profile["roles"] == [] and profile["permissions"] == []
    assert "password_hash" not in profile and "token_version" not in profile
    assert "password_hash" not in member.model_dump() and member.password_hash.startswith("$argon2")
    assert PASSWORD not in member.password_hash
    failures = []
    for username, password in [("member", "wrong"), ("unknown", PASSWORD)]:
        result = await client.post("/auth/login", json={"username": username, "password": password})
        assert result.status_code == 401
        failures.append(result.json())
    assert failures[0] == failures[1]
    async with database.session() as session:
        assert (await session.get(User, member.id)).username == "member"


async def test_management_is_admin_only_and_member_cannot_escalate(client, settings, accounts):
    member_headers = await login(client)
    for path in ("/users", "/roles", "/permissions"):
        assert (await client.get(path, headers=member_headers)).status_code == 403
        assert (await client.get(path)).status_code == 401
    fake = headers(settings, accounts["member"], permissions=["products:write"], is_superuser=True)
    assert (await client.get("/users", headers=fake)).status_code == 403
    assert (await client.get("/products", headers=fake)).status_code == 403


async def test_role_grants_permissions_and_changes_apply_to_existing_token(
    client, settings, accounts
):
    admin = headers(settings, accounts["admin"])
    member = await login(client)
    assert (await client.get("/products", headers=member)).status_code == 403
    role = await grant(client, admin, accounts["member"].id, ["products:read"])
    assert (await client.get("/products", headers=member)).status_code == 200
    assert (await client.get("/v1/nested/dependency", headers=member)).status_code == 200
    assert (await client.get("/v1/nested/decorated", headers=member)).status_code == 403
    assert (
        await client.post(
            "/products", headers=member, json={"name": "A", "price_cents": 100, "stock": 1}
        )
    ).status_code == 403
    profile = (await client.get("/users/me", headers=member)).json()
    assert profile["roles"] == ["reader"] and profile["permissions"] == ["products:read"]
    assert (
        await client.patch(
            f"/roles/{role['id']}",
            headers=admin,
            json={"permissions": ["products:read", "orders:read"]},
        )
    ).status_code == 200
    assert (await client.get("/v1/nested/decorated", headers=member)).status_code == 200
    assert (
        await client.patch(f"/roles/{role['id']}", headers=admin, json={"permissions": []})
    ).status_code == 200
    assert (await client.get("/products", headers=member)).status_code == 403


async def test_admin_creates_updates_lists_and_deletes_users(client, settings, accounts):
    admin = headers(settings, accounts["admin"])
    response = await client.post(
        "/users", headers=admin, json={"username": " New_User ", "password": PASSWORD}
    )
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["username"] == "new_user" and created["is_superuser"] is False
    assert "password_hash" not in response.text and PASSWORD not in response.text
    assert (await client.get("/users?limit=1", headers=admin)).json()["total"] == 3
    assert (await client.get(f"/users/{created['id']}", headers=admin)).status_code == 200
    assert (
        await client.patch(
            f"/users/{created['id']}", headers=admin, json={"display_name": "New name"}
        )
    ).json()["display_name"] == "New name"
    assert (
        await client.post(
            "/users", headers=admin, json={"username": "NEW_USER", "password": PASSWORD}
        )
    ).status_code == 409
    assert (await client.delete(f"/users/{created['id']}", headers=admin)).status_code == 204
    assert (await client.get(f"/users/{created['id']}", headers=admin)).status_code == 404


async def test_disable_and_reenable_account_invalidates_old_tokens(client, settings, accounts):
    admin = headers(settings, accounts["admin"])
    member = await login(client)
    user_id = accounts["member"].id
    assert (
        await client.patch(f"/users/{user_id}", headers=admin, json={"is_active": False})
    ).status_code == 200
    assert (await client.get("/users/me", headers=member)).status_code == 401
    assert (
        await client.post("/auth/login", json={"username": "member", "password": PASSWORD})
    ).status_code == 401
    assert (
        await client.patch(f"/users/{user_id}", headers=admin, json={"is_active": True})
    ).status_code == 200
    assert (await client.get("/users/me", headers=member)).status_code == 401
    assert (await client.get("/users/me", headers=await login(client))).status_code == 200


async def test_own_password_change_and_admin_reset_revoke_tokens(client, settings, accounts):
    admin = headers(settings, accounts["admin"])
    member = await login(client)
    assert (
        await client.post(
            "/users/me/password",
            headers=member,
            json={"current_password": "wrong", "new_password": NEW_PASSWORD},
        )
    ).status_code == 400
    assert (
        await client.post(
            "/users/me/password",
            headers=member,
            json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
        )
    ).status_code == 204
    assert (await client.get("/users/me", headers=member)).status_code == 401
    member = await login(client, password=NEW_PASSWORD)
    response = await client.patch(
        f"/users/{accounts['member'].id}", headers=admin, json={"password": PASSWORD}
    )
    assert response.status_code == 200 and "password_hash" not in response.text
    assert (await client.get("/users/me", headers=member)).status_code == 401
    await login(client)


async def test_unknown_user_missing_version_and_deleted_user_tokens_are_rejected(
    client, settings, accounts
):
    admin = headers(settings, accounts["admin"])
    for subject, claims in [
        ("missing-user", {"ver": 0}),
        (accounts["member"].id, {}),
        (accounts["member"].id, {"ver": True}),
    ]:
        token = create_access_token(settings, subject, claims=claims)
        assert (
            await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        ).status_code == 401
    member = await login(client)
    assert (
        await client.delete(f"/users/{accounts['member'].id}", headers=admin)
    ).status_code == 204
    assert (await client.get("/users/me", headers=member)).status_code == 401


async def test_role_assignment_validation_removal_and_deletion(client, settings, accounts):
    admin = headers(settings, accounts["admin"])
    member = await login(client)
    user_id = accounts["member"].id
    role = await grant(client, admin, user_id, ["products:read"])
    assert (await client.get(f"/users/{user_id}/roles", headers=admin)).json()[0][
        "name"
    ] == "reader"
    assert (
        await client.put(f"/users/{user_id}/roles", headers=admin, json={"role_ids": ["missing"]})
    ).status_code == 404
    assert (await client.get("/products", headers=member)).status_code == 200
    assert (await client.delete(f"/roles/{role['id']}", headers=admin)).status_code == 204
    assert (await client.get("/products", headers=member)).status_code == 403
    assert (await client.get("/roles", headers=admin)).json()["total"] == 0


async def test_superusers_cannot_be_disabled_or_deleted(client, settings, accounts):
    admin = headers(settings, accounts["admin"])
    user_id = accounts["admin"].id
    assert (
        await client.patch(f"/users/{user_id}", headers=admin, json={"is_active": False})
    ).status_code == 409
    assert (await client.delete(f"/users/{user_id}", headers=admin)).status_code == 409
    assert (await client.get("/products", headers=admin)).status_code == 200


async def test_input_validation_does_not_echo_passwords_or_allow_admin_escalation(
    client, settings, accounts
):
    admin = headers(settings, accounts["admin"])
    for payload in [
        {"username": "new", "password": "tiny1"},
        {"username": "new", "password": PASSWORD, "is_superuser": True},
    ]:
        result = await client.post("/users", headers=admin, json=payload)
        assert result.status_code == 422
        assert all("input" not in item for item in result.json()["detail"])
        assert payload["password"] not in result.text
    assert (
        await client.post("/roles", headers=admin, json={"name": "bad", "permissions": ["*"]})
    ).status_code == 422
    assert (
        await client.patch(
            f"/users/{accounts['member'].id}", headers=admin, json={"is_superuser": True}
        )
    ).status_code == 422


async def test_permissions_switch_can_be_off_without_opening_management(database, accounts):
    settings = Settings(auth_enabled=True, auth_secret_key=SECRET, users_enabled=True)
    app = create_application(settings, database=database)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            member = await login(client)
            assert (await client.get("/products", headers=member)).status_code == 200
            assert (await client.get("/users", headers=member)).status_code == 403
            assert (await client.get("/roles", headers=member)).status_code == 404


async def test_cli_bootstrap_admin_and_local_token(database, monkeypatch):
    from rapidkit.cli import create_admin, issue_local_token

    monkeypatch.setenv("RAPIDKIT_DATABASE_URL", str(database.engine.url))
    monkeypatch.setenv("RAPIDKIT_AUTH_ENABLED", "true")
    monkeypatch.setenv("RAPIDKIT_AUTH_SECRET_KEY", SECRET)
    monkeypatch.setenv("RAPIDKIT_USERS_ENABLED", "true")
    user_id = await create_admin("bootstrap", PASSWORD)
    async with database.session() as session:
        assert (await session.get(User, user_id)).is_superuser
    token = await issue_local_token(user_id)
    import jwt

    claims = jwt.decode(
        token, SECRET, algorithms=["HS256"], audience="rapidkit-api", issuer="rapidkit"
    )
    assert claims["ver"] == 0 and claims["sub"] == user_id
    with pytest.raises(ValueError, match="active local user"):
        await issue_local_token("does-not-exist")


def test_feature_flag_dependencies_and_public_permission_conflicts():
    with pytest.raises(ValidationError):
        Settings(users_enabled=True)
    with pytest.raises(ValidationError):
        Settings(permissions_enabled=True)
    with pytest.raises(ValueError):

        @public_endpoint
        @permissions("products:read")
        def first():
            pass

    with pytest.raises(ValueError):

        @permissions("products:read")
        @public_endpoint
        def second():
            pass
