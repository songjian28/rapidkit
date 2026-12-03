from typing import Generic, TypeVar

from fastapi import Request
from pydantic import BaseModel

from rapidkit.db import Database
from rapidkit.ownership import DataContext

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    offset: int
    limit: int


class BusinessError(Exception):
    def __init__(self, message: str, *, code: str = "business_error", status_code: int = 400):
        self.message = message
        self.code = code
        self.status_code = status_code


def get_database(request: Request) -> Database:
    return request.app.state.database


def request_data_context(request: Request) -> DataContext:
    # The global authentication dependency resolves the database-backed user first.
    user = getattr(request.state, "user", None)
    return DataContext(
        actor_id=user.subject if user is not None else None,
        is_admin=user.is_superuser if user is not None else False,
        ownership_enabled=request.app.state.settings.ownership_enabled,
    )


async def get_session(request: Request):
    """Provide a session only; the business service owns commit/rollback."""
    database: Database = request.app.state.database
    async with database.session(context=request_data_context(request)) as session:
        yield session


async def get_transaction(request: Request):
    """Optional request-level transaction dependency for small endpoints.

    Use Depends(get_transaction, scope="function") to commit before sending
    a successful response. Do not call session.begin() again in the service.
    """
    database: Database = request.app.state.database
    async with database.transaction(context=request_data_context(request)) as session:
        yield session
