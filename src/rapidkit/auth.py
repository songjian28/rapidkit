"""Optional HS256 Bearer JWT authentication, independent of application user storage."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import uuid4

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from rapidkit.config import Settings

bearer = HTTPBearer(auto_error=False, scheme_name="BearerJWT", description="JWT access token")
Credentials = Annotated[HTTPAuthorizationCredentials | None, Security(bearer)]


class AuthUser(BaseModel):
    subject: str
    claims: dict[str, Any] = Field(default_factory=dict, repr=False, exclude=True)
    user_id: str | None = Field(default=None, exclude=True)
    is_superuser: bool = Field(default=False, exclude=True)
    roles: list[str] = Field(default_factory=list, exclude=True)
    permissions: set[str] = Field(default_factory=set, exclude=True)


def _jwt():
    try:
        import jwt
    except ImportError as error:
        raise RuntimeError(
            "JWT authentication requires the rapidkit[auth] optional dependency"
        ) from error
    return jwt


def _key(settings: Settings) -> str:
    if settings.auth_secret_key is None:
        raise ValueError("Configure RAPIDKIT_AUTH_SECRET_KEY before signing or verifying tokens")
    return settings.auth_secret_key.get_secret_value()


def ensure_auth_available(settings: Settings) -> None:
    _key(settings)
    _jwt()


def create_access_token(
    settings: Settings,
    subject: str,
    *,
    claims: Mapping[str, Any] | None = None,
) -> str:
    """Call only after the application's own identity verification has succeeded."""
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 128:
        raise ValueError("Token subject must be a nonempty string")
    extra = dict(claims or {})
    if extra.keys() & {"sub", "exp", "iat", "nbf", "iss", "aud", "jti"}:
        raise ValueError("Additional claims cannot override registered JWT claims")
    now = datetime.now(UTC)
    return _jwt().encode(
        {
            **extra,
            "sub": subject,
            "iat": now,
            "exp": now + timedelta(minutes=settings.auth_token_expire_minutes),
            "iss": settings.auth_issuer,
            "aud": settings.auth_audience,
            "jti": uuid4().hex,
        },
        _key(settings),
        algorithm="HS256",
        headers={"typ": "JWT"},
    )


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Missing or invalid bearer token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _authenticate(settings: Settings, credentials: HTTPAuthorizationCredentials | None) -> AuthUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()
    jwt = _jwt()
    key = _key(settings)
    try:
        claims = jwt.decode(
            credentials.credentials,
            key,
            algorithms=["HS256"],
            audience=settings.auth_audience,
            issuer=settings.auth_issuer,
            options={"require": ["sub", "exp", "iss", "aud"], "strict_aud": True},
        )
        if (
            not isinstance(claims["sub"], str)
            or not claims["sub"].strip()
            or len(claims["sub"]) > 128
        ):
            raise ValueError("Empty subject")
        return AuthUser(subject=claims["sub"], claims=claims)
    except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError):
        raise _unauthorized() from None


async def get_current_user(request: Request, credentials: Credentials) -> AuthUser | None:
    settings: Settings = request.app.state.settings
    if not settings.auth_enabled:
        return None
    user = getattr(request.state, "user", None)
    if user is None:
        user = _authenticate(settings, credentials)
        if settings.users_enabled:
            from rapidkit.users.service import resolve_user

            user = await resolve_user(request.app.state.database, user)
        request.state.user = user
    return user


def public_endpoint[Endpoint: Callable](endpoint: Endpoint) -> Endpoint:
    """Exempt an explicitly marked endpoint from the global authentication dependency.

    Place this BELOW @app.get/post/etc. create_app also marks it public in OpenAPI.
    """
    if getattr(endpoint, "__rapidkit_permissions__", ()):
        raise ValueError("An endpoint requiring permissions cannot be public")
    setattr(endpoint, "__rapidkit_public__", True)
    return endpoint


async def authenticate_request(request: Request, credentials: Credentials) -> None:
    if getattr(request.scope.get("endpoint"), "__rapidkit_public__", False):
        return
    user = await get_current_user(request, credentials)
    if request.app.state.settings.permissions_enabled:
        from rapidkit.permissions import check_permissions

        check_permissions(
            user, getattr(request.scope.get("endpoint"), "__rapidkit_permissions__", ())
        )


CurrentUser = Annotated[AuthUser | None, Depends(get_current_user)]
