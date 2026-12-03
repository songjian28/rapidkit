import time
from uuid import uuid4

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


class User(SQLModel, table=True):
    __tablename__ = "rapidkit_users"

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True, max_length=32)
    username: str = Field(unique=True, index=True, max_length=64)
    password_hash: str = Field(max_length=255, exclude=True, repr=False)
    display_name: str = Field(default="", max_length=120)
    is_active: bool = True
    is_superuser: bool = False
    token_version: int = Field(default=0, exclude=True, repr=False)
    created_at: float = Field(default_factory=time.time)


class Role(SQLModel, table=True):
    __tablename__ = "rapidkit_roles"

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True, max_length=32)
    name: str = Field(unique=True, index=True, max_length=64)
    description: str = Field(default="", max_length=255)
    permissions: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))


class UserRole(SQLModel, table=True):
    __tablename__ = "rapidkit_user_roles"

    user_id: str = Field(primary_key=True, foreign_key="rapidkit_users.id", max_length=32)
    role_id: str = Field(primary_key=True, foreign_key="rapidkit_roles.id", max_length=32)
