from functools import lru_cache

from fastapi import HTTPException
from sqlalchemy import update
from sqlmodel import select
from starlette.concurrency import run_in_threadpool

from rapidkit.api import BusinessError
from rapidkit.users.models import Role, User, UserRole
from rapidkit.users.schemas import UserCreate


@lru_cache
def _password_hasher():
    try:
        from pwdlib import PasswordHash
    except ImportError as error:
        raise RuntimeError(
            "User management requires the rapidkit[users] optional dependency"
        ) from error
    return PasswordHash.recommended()


def ensure_users_available():
    _password_hasher()


@lru_cache
def _dummy_hash():
    return _password_hasher().hash("not-a-user-password-for-timing-only")


async def hash_password(password: str) -> str:
    return await run_in_threadpool(_password_hasher().hash, password)


async def verify_password(password: str, encoded: str) -> bool:
    from pwdlib.exceptions import UnknownHashError

    try:
        return await run_in_threadpool(_password_hasher().verify, password, encoded)
    except (ValueError, UnknownHashError):
        return False


async def authenticate_password(database, username: str, password: str) -> User:
    async with database.session() as session:
        user = (await session.exec(select(User).where(User.username == username))).first()
    encoded = user.password_hash if user is not None else await run_in_threadpool(_dummy_hash)
    valid = await verify_password(password, encoded)
    if user is None or not valid or not user.is_active:
        raise HTTPException(
            401, "Invalid username or password", headers={"WWW-Authenticate": "Bearer"}
        )
    return user


async def create_user(session, data: UserCreate, *, superuser=False) -> User:
    if (
        await session.exec(select(User.id).where(User.username == data.username))
    ).first() is not None:
        raise BusinessError("Username already exists", code="username_exists", status_code=409)
    user = User(
        username=data.username,
        display_name=data.display_name,
        is_superuser=superuser,
        password_hash=await hash_password(data.password.get_secret_value()),
    )
    session.add(user)
    await session.flush()
    return user


async def resolve_user(database, identity):
    """Use a separate short-lived session, never the business transaction's session."""
    from rapidkit.auth import _unauthorized

    async with database.session() as session:
        user = await session.get(User, identity.subject)
        version = identity.claims.get("ver")
        if (
            user is None
            or not user.is_active
            or type(version) is not int
            or version != user.token_version
        ):
            raise _unauthorized()
        roles = (
            await session.exec(
                select(Role)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(UserRole.user_id == user.id)
            )
        ).all()
        identity.user_id = user.id
        identity.is_superuser = user.is_superuser
        identity.roles = sorted(role.name for role in roles)
        identity.permissions = {code for role in roles for code in role.permissions}
    return identity


async def change_user(session, user_id: str, values: dict):
    """Increment the credential version atomically to invalidate pre-change tokens."""
    await session.exec(
        update(User)
        .where(User.id == user_id)
        .values(**values, token_version=User.token_version + 1)
        .execution_options(synchronize_session="fetch")
    )
    await session.flush()
