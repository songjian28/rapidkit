from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field, field_validator


class AdminColumn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z_][a-z0-9_]*$")
    label: str
    format: Literal["text", "id", "money", "datetime", "boolean", "status"] = "text"


class AdminField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z_][a-z0-9_]*$")
    label: str
    kind: Literal["text", "number", "password", "boolean", "textarea", "permissions"] = "text"
    required: bool = True
    minimum: int | None = None
    maximum: int | None = None
    max_length: int | None = None
    min_length: int | None = None
    create_only: bool = False
    edit_only: bool = False
    help: str = ""


class AdminDetailAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=80)
    path: str
    permission: str | None = None
    not_found_message: str = "记录不存在或当前账号不可访问。"

    @field_validator("path")
    @classmethod
    def local_template(cls, value):
        expanded = value.replace("{id}", "record")
        if (
            not expanded.startswith("/")
            or expanded.startswith("//")
            or any(character in expanded for character in "?#\\{}")
        ):
            raise ValueError(
                "Detail actions require a same-origin path with only an optional {id} placeholder"
            )
        return value


class AdminModule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    title: str
    description: str = ""
    item_label: str | None = None
    icon: Literal["users", "shield", "key", "box", "clipboard", "tasks", "layers"] = "layers"
    kind: Literal["resource", "users", "roles", "permissions", "tasks"] = "resource"
    endpoint: str
    admin_only: bool = False
    read_permission: str | None = None
    write_permission: str | None = None
    can_create: bool = False
    can_edit: bool = False
    can_delete: bool = False
    edit_method: Literal["PATCH", "PUT"] = "PATCH"
    columns: list[AdminColumn] = Field(default_factory=list)
    fields: list[AdminField] = Field(default_factory=list)
    detail_actions: list[AdminDetailAction] = Field(default_factory=list)

    @field_validator("key")
    @classmethod
    def reserved_keys(cls, value):
        if value in {"overview", "profile"}:
            raise ValueError("overview and profile are reserved page keys")
        return value

    @field_validator("endpoint")
    @classmethod
    def local_endpoint(cls, value):
        if (
            value == "/"
            or not value.startswith("/")
            or value.startswith("//")
            or any(c in value for c in "?#\\")
        ):
            raise ValueError("Admin endpoints must be same-origin absolute API paths")
        return value.rstrip("/")


def register_admin_module(app: FastAPI, module: AdminModule):
    registry = getattr(app.state, "admin_modules", None)
    if registry is None:
        raise ValueError("Enable admin_enabled before registering admin modules")
    if module.key in registry:
        raise ValueError(f"Duplicate admin module: {module.key}")
    registry[module.key] = module.model_copy(deep=True)


def visible_modules(app, user):
    settings = app.state.settings
    modules = []
    for module in app.state.admin_modules.values():
        if module.admin_only and not user.is_superuser:
            continue
        if (
            settings.permissions_enabled
            and module.read_permission
            and not user.is_superuser
            and module.read_permission not in user.permissions
        ):
            continue
        entry = module.model_dump()
        entry["detail_actions"] = [
            action.model_dump()
            for action in module.detail_actions
            if user.is_superuser
            or not settings.permissions_enabled
            or not action.permission
            or action.permission in user.permissions
        ]
        writable = (
            user.is_superuser
            or not settings.permissions_enabled
            or module.write_permission is not None
            and module.write_permission in user.permissions
        )
        for action in ("can_create", "can_edit", "can_delete"):
            entry[action] = entry[action] and writable
        modules.append(entry)
    return modules
