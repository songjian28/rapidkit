from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

PermissionCode = Annotated[
    str, Field(pattern=r"^[a-z][a-z0-9_.-]*:[a-z][a-z0-9_.-]*$", max_length=120)
]
Password = Annotated[SecretStr, Field(min_length=12, max_length=128)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class UsernameInput(Input):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9_.@+\-]+$")

    @field_validator("username", mode="before")
    @classmethod
    def normalize_username(cls, value):
        return value.strip().casefold() if isinstance(value, str) else value


class Login(UsernameInput):
    password: SecretStr = Field(min_length=1, max_length=128)


class TokenRead(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserCreate(UsernameInput):
    password: Password
    display_name: str = Field(default="", max_length=120)


class Patch(Input):
    @model_validator(mode="after")
    def reject_empty_or_null(self):
        if not self.model_fields_set or any(
            getattr(self, name) is None for name in self.model_fields_set
        ):
            raise ValueError("Supply at least one non-null field; explicit null is not supported")
        return self


class UserPatch(Patch):
    display_name: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None
    password: Password | None = None


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str
    display_name: str
    is_active: bool
    is_superuser: bool
    created_at: float


class UserProfile(UserRead):
    roles: list[str]
    permissions: list[str]


class PasswordChange(Input):
    current_password: SecretStr = Field(min_length=1, max_length=128)
    new_password: Password


class RoleCreate(Input):
    name: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9_.-]*$")
    description: str = Field(default="", max_length=255)
    permissions: list[PermissionCode] = Field(default_factory=list, max_length=100)

    @field_validator("permissions")
    @classmethod
    def unique_permissions(cls, value):
        return sorted(set(value))


class RolePatch(Patch):
    description: str | None = Field(default=None, max_length=255)
    permissions: list[PermissionCode] | None = Field(default=None, max_length=100)

    @field_validator("permissions")
    @classmethod
    def unique_permissions(cls, value):
        return sorted(set(value)) if value is not None else value


class RoleRead(RoleCreate):
    model_config = ConfigDict(from_attributes=True)
    id: str


class RoleAssignment(Input):
    role_ids: list[Annotated[str, Field(min_length=1, max_length=32)]] = Field(max_length=100)
