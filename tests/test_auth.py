import builtins
import os
import time

import jwt
import pytest
from fastapi import APIRouter
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.main import create_application
from rapidkit import Settings, create_app
from rapidkit.auth import CurrentUser, create_access_token, public_endpoint
from rapidkit.cli import main

SECRET = "test-only-secret-key-not-for-deployment-" * 2


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in os.environ:
        if name.startswith("RAPIDKIT_"):
            monkeypatch.delenv(name)


@pytest.fixture
def settings():
    return Settings(auth_enabled=True, auth_secret_key=SECRET)


@pytest.fixture
async def client(database, settings):
    app = create_application(settings, database=database)

    @app.get("/identity")
    async def identity(user: CurrentUser):
        return {"subject": user.subject, "team": user.claims.get("team")}

    router = APIRouter()

    @router.get("/private-router")
    async def private_router():
        return {"ok": True}

    @router.get("/public-info")
    @public_endpoint
    async def public_info():
        return {"public": True}

    app.include_router(router)
    app.include_router(router, prefix="/v1")
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client


def signed(settings, **changes):
    claims = {
        "sub": "alice",
        "exp": int(time.time()) + 300,
        "iss": settings.auth_issuer,
        "aud": settings.auth_audience,
    }
    claims.update(changes)
    return jwt.encode(claims, SECRET, algorithm="HS256")


async def test_enabled_auth_protects_all_business_routes(client):
    for path in (
        "/products",
        "/orders/1",
        "/tasks/unknown",
        "/auth/me",
        "/private-router",
        "/v1/private-router",
    ):
        response = await client.get(path)
        assert response.status_code == 401, path
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.json() == {"detail": "Missing or invalid bearer token"}
    response = await client.post("/products", json={"name": "A", "price_cents": 100, "stock": 1})
    assert response.status_code == 401


async def test_token_grants_access_and_identity_is_available(client, settings):
    token = create_access_token(settings, "alice", claims={"team": "research"})
    headers = {"Authorization": f"Bearer {token}"}
    assert (await client.get("/products", headers=headers)).status_code == 200
    assert (await client.get("/auth/me", headers=headers)).json() == {"subject": "alice"}
    assert (await client.get("/identity", headers=headers)).json() == {
        "subject": "alice",
        "team": "research",
    }
    response = await client.post(
        "/products", headers=headers, json={"name": "A", "price_cents": 100, "stock": 1}
    )
    assert response.status_code == 201
    assert (
        await client.get("/products", headers={"Authorization": f"bearer {token}"})
    ).status_code == 200


@pytest.mark.parametrize(
    "changes",
    [
        {"exp": 1},
        {"sub": ""},
        {"sub": " "},
        {"sub": 42},
        {"sub": None},
        {"iss": "other"},
        {"aud": "other"},
        {"aud": ["rapidkit-api"]},
        {"nbf": 9999999999},
        {"iat": 9999999999},
        {"exp": "bad"},
        {"exp": []},
    ],
)
async def test_bad_claims_are_rejected(client, settings, changes):
    response = await client.get(
        "/auth/me",
        headers={
            "Authorization": f"Bearer {signed(settings, **changes)}",
        },
    )
    assert response.status_code == 401


@pytest.mark.parametrize("missing", ["sub", "exp", "iss", "aud"])
async def test_required_claims(client, settings, missing):
    claims = {
        "sub": "alice",
        "exp": int(time.time()) + 300,
        "iss": settings.auth_issuer,
        "aud": settings.auth_audience,
    }
    del claims[missing]
    token = jwt.encode(claims, SECRET, algorithm="HS256")
    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    ).status_code == 401


async def test_wrong_key_algorithm_and_malformed_tokens_are_rejected(client, settings):
    claims = {
        "sub": "alice",
        "exp": int(time.time()) + 300,
        "iss": settings.auth_issuer,
        "aud": settings.auth_audience,
    }
    invalid = [
        jwt.encode(claims, "wrong-key-" * 5, algorithm="HS256"),
        jwt.encode(claims, SECRET, algorithm="HS384"),
        jwt.encode(claims, "", algorithm="none"),
        "not-a-jwt",
    ]
    for token in invalid:
        response = await client.get("/products", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401
    assert (
        await client.get("/products", headers={"Authorization": "Basic abc"})
    ).status_code == 401


async def test_public_routes_and_openapi(client):
    for path in ("/health/live", "/health/ready", "/public-info", "/v1/public-info"):
        assert (await client.get(path)).status_code == 200
        assert (
            await client.get(path, headers={"Authorization": "Bearer invalid"})
        ).status_code == 200
    schema = (await client.get("/openapi.json")).json()
    assert schema["paths"]["/products"]["get"]["security"] == [{"BearerJWT": []}]
    for path in ("/health/live", "/health/ready", "/public-info", "/v1/public-info"):
        assert schema["paths"][path]["get"]["security"] == []
    assert (await client.get("/docs")).status_code == 200


async def test_disabled_auth_keeps_existing_behavior(database):
    app = create_application(Settings(), database=database)

    @app.get("/identity")
    async def identity(user: CurrentUser):
        return {"anonymous": user is None}

    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/products")).status_code == 200
            assert (await client.get("/identity")).json() == {"anonymous": True}
            assert (await client.get("/auth/me")).status_code == 404
            schema = (await client.get("/openapi.json")).json()
            assert "security" not in schema["paths"]["/products"]["get"]


def test_secret_settings_and_claims_are_not_exposed(settings):
    assert SECRET not in repr(settings)
    assert SECRET not in settings.model_dump_json()
    with pytest.raises(ValidationError):
        Settings(auth_enabled=True)
    with pytest.raises(ValidationError):
        Settings(auth_enabled=True, auth_secret_key="short")
    with pytest.raises(ValidationError):
        Settings(auth_secret_key=" " * 40)
    with pytest.raises(ValidationError):
        Settings(auth_token_expire_minutes=0)
    with pytest.raises(ValidationError) as error:
        Settings(auth_secret_key=SECRET, task_timeout_seconds=100, task_lease_seconds=1)
    assert SECRET not in str(error.value)


def test_token_signing_requires_a_key_and_preserves_registered_claims(settings):
    with pytest.raises(ValueError, match="SECRET_KEY"):
        create_access_token(Settings(), "alice")
    with pytest.raises(ValueError, match="subject"):
        create_access_token(settings, " ")
    with pytest.raises(ValueError, match="override"):
        create_access_token(settings, "alice", claims={"exp": 9999999999})
    claims = jwt.decode(
        create_access_token(settings, "alice"),
        SECRET,
        algorithms=["HS256"],
        issuer="rapidkit",
        audience="rapidkit-api",
    )
    assert claims["sub"] == "alice" and claims["jti"]
    assert claims["exp"] - claims["iat"] == 30 * 60


def test_optional_dependency_not_needed_when_disabled(monkeypatch):
    original_import = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name == "jwt":
            raise ImportError("Simulated missing optional dependency")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked)
    app = create_app(Settings())
    assert app.state.settings.auth_enabled is False
    with pytest.raises(RuntimeError, match=r"rapidkit\[auth\]"):
        create_app(Settings(auth_enabled=True, auth_secret_key=SECRET))


def test_token_cli_uses_environment_settings(monkeypatch, capsys):
    monkeypatch.setenv("RAPIDKIT_AUTH_SECRET_KEY", SECRET)
    monkeypatch.setattr("sys.argv", ["rapidkit", "token", "--subject", "cli-user"])
    main()
    token = capsys.readouterr().out.strip()
    claims = jwt.decode(
        token, SECRET, algorithms=["HS256"], audience="rapidkit-api", issuer="rapidkit"
    )
    assert claims["sub"] == "cli-user"
