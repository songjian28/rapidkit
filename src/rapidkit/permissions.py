from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from rapidkit.auth import AuthUser, CurrentUser

BUILTIN_PERMISSIONS = [
    "tasks:read",
]


def _codes(codes):
    from rapidkit.users.schemas import RoleCreate

    if not codes:
        raise ValueError("At least one permission code is required")
    return tuple(RoleCreate(name="validation", permissions=list(codes)).permissions)


def check_permissions(user: AuthUser | None, codes):
    if user is None or (not user.is_superuser and not set(codes).issubset(user.permissions)):
        raise HTTPException(403, "Permission denied")


def permissions(*codes: str):
    """Mark a route's required permissions. Global authentication enforces all of them."""
    required = _codes(codes)

    def decorate[Endpoint: Callable](endpoint: Endpoint) -> Endpoint:
        if getattr(endpoint, "__rapidkit_public__", False):
            raise ValueError("A public endpoint cannot require permissions")
        setattr(endpoint, "__rapidkit_permissions__", required)
        return endpoint

    return decorate


def require_permissions(*codes: str):
    """Dependency form for per-router or per-endpoint authorization."""
    required = _codes(codes)

    async def dependency(request: Request, user: CurrentUser):
        if request.app.state.settings.permissions_enabled:
            check_permissions(user, required)
        return user

    return dependency


async def require_admin(user: CurrentUser):
    # Management operations are always restricted, even when business RBAC is disabled.
    if user is None or not user.is_superuser:
        raise HTTPException(403, "Administrator access required")
    return user


AdminUser = Annotated[AuthUser, Depends(require_admin)]
