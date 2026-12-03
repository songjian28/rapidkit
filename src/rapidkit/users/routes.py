from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from rapidkit.api import BusinessError, Page, get_session
from rapidkit.auth import CurrentUser, create_access_token, public_endpoint
from rapidkit.permissions import BUILTIN_PERMISSIONS, require_admin
from rapidkit.repository import Repository
from rapidkit.users.models import Role, User, UserRole
from rapidkit.users.schemas import (
    Login,
    PasswordChange,
    RoleAssignment,
    RoleCreate,
    RolePatch,
    RoleRead,
    TokenRead,
    UserCreate,
    UserPatch,
    UserProfile,
    UserRead,
)
from rapidkit.users.service import (
    authenticate_password,
    change_user,
    create_user,
    hash_password,
    verify_password,
)

Session = Annotated[AsyncSession, Depends(get_session)]
account_router = APIRouter(tags=["account"])
users_router = APIRouter(prefix="/users", tags=["users"], dependencies=[Depends(require_admin)])
roles_router = APIRouter(tags=["roles"], dependencies=[Depends(require_admin)])


def conflict(error: IntegrityError):
    return BusinessError(
        "Username, role name or assignment already exists",
        code="identity_conflict",
        status_code=409,
    )


async def get_or_404(session, model, key):
    entity = await session.get(model, key)
    if entity is None:
        raise BusinessError("Record not found", code="not_found", status_code=404)
    return entity


@account_router.post("/auth/login", response_model=TokenRead)
@public_endpoint
async def login(data: Login, request: Request, response: Response):
    user = await authenticate_password(
        request.app.state.database, data.username, data.password.get_secret_value()
    )
    settings = request.app.state.settings
    token = create_access_token(settings, user.id, claims={"ver": user.token_version})
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return TokenRead(access_token=token, expires_in=settings.auth_token_expire_minutes * 60)


@account_router.get("/users/me", response_model=UserProfile)
async def profile(user: CurrentUser, session: Session):
    entity = await get_or_404(session, User, user.user_id)
    return UserProfile(
        **UserRead.model_validate(entity).model_dump(),
        roles=user.roles,
        permissions=sorted(user.permissions),
    )


@account_router.post("/users/me/password", status_code=204)
async def own_password(data: PasswordChange, user: CurrentUser, session: Session):
    async with session.begin():
        entity = await get_or_404(session, User, user.user_id)
        if not await verify_password(
            data.current_password.get_secret_value(), entity.password_hash
        ):
            raise HTTPException(400, "Current password is incorrect")
        await change_user(
            session,
            entity.id,
            {
                "password_hash": await hash_password(data.new_password.get_secret_value()),
            },
        )
    return Response(status_code=204)


@users_router.post("", response_model=UserRead, status_code=201)
async def add_user(data: UserCreate, session: Session):
    try:
        async with session.begin():
            user = await create_user(session, data)
    except IntegrityError as error:
        raise conflict(error) from error
    return user


@users_router.get("", response_model=Page[UserRead])
async def list_users(
    session: Session, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)
):
    items, total = await Repository(User, session).page(offset=offset, limit=limit)
    return {"items": items, "total": total, "offset": offset, "limit": limit}


@users_router.get("/{user_id}", response_model=UserRead)
async def user_detail(user_id: str, session: Session):
    return await get_or_404(session, User, user_id)


@users_router.patch("/{user_id}", response_model=UserRead)
async def edit_user(user_id: str, data: UserPatch, session: Session):
    async with session.begin():
        user = await get_or_404(session, User, user_id)
        values = data.model_dump(exclude_unset=True, exclude={"password"})
        if user.is_superuser and values.get("is_active") is False:
            raise BusinessError(
                "Superusers cannot be disabled via the management API", status_code=409
            )
        if data.password is not None:
            values["password_hash"] = await hash_password(data.password.get_secret_value())
        await change_user(session, user_id, values)
        await session.refresh(user)
    return user


@users_router.delete("/{user_id}", status_code=204)
async def remove_user(user_id: str, session: Session):
    async with session.begin():
        user = await get_or_404(session, User, user_id)
        if user.is_superuser:
            raise BusinessError(
                "Superusers cannot be deleted via the management API", status_code=409
            )
        await session.exec(delete(UserRole).where(UserRole.user_id == user_id))
        await session.delete(user)
    return Response(status_code=204)


@roles_router.get("/permissions")
async def permission_catalog():
    return {"items": BUILTIN_PERMISSIONS}


@roles_router.post("/roles", response_model=RoleRead, status_code=201)
async def add_role(data: RoleCreate, session: Session):
    try:
        async with session.begin():
            role = await Repository(Role, session).add(data.model_dump())
    except IntegrityError as error:
        raise conflict(error) from error
    return role


@roles_router.get("/roles", response_model=Page[RoleRead])
async def list_roles(
    session: Session, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)
):
    items, total = await Repository(Role, session).page(offset=offset, limit=limit)
    return {"items": items, "total": total, "offset": offset, "limit": limit}


@roles_router.get("/roles/{role_id}", response_model=RoleRead)
async def role_detail(role_id: str, session: Session):
    return await get_or_404(session, Role, role_id)


@roles_router.patch("/roles/{role_id}", response_model=RoleRead)
async def edit_role(role_id: str, data: RolePatch, session: Session):
    async with session.begin():
        role = await get_or_404(session, Role, role_id)
        role.sqlmodel_update(data.model_dump(exclude_unset=True))
        await session.flush()
    return role


@roles_router.delete("/roles/{role_id}", status_code=204)
async def remove_role(role_id: str, session: Session):
    async with session.begin():
        role = await get_or_404(session, Role, role_id)
        await session.exec(delete(UserRole).where(UserRole.role_id == role_id))
        await session.delete(role)
    return Response(status_code=204)


@roles_router.put("/users/{user_id}/roles", response_model=list[RoleRead])
async def assign_roles(user_id: str, data: RoleAssignment, session: Session):
    try:
        async with session.begin():
            await get_or_404(session, User, user_id)
            ids = set(data.role_ids)
            roles = list((await session.exec(select(Role).where(Role.id.in_(ids)))).all())
            if len(roles) != len(ids):
                raise BusinessError("One or more roles do not exist", status_code=404)
            await session.exec(delete(UserRole).where(UserRole.user_id == user_id))
            session.add_all(UserRole(user_id=user_id, role_id=key) for key in sorted(ids))
            await session.flush()
    except IntegrityError as error:
        raise conflict(error) from error
    return sorted(roles, key=lambda role: role.name)


@roles_router.get("/users/{user_id}/roles", response_model=list[RoleRead])
async def user_roles(user_id: str, session: Session):
    await get_or_404(session, User, user_id)
    return (
        await session.exec(
            select(Role)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user_id)
            .order_by(Role.name)
        )
    ).all()
