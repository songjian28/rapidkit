from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RAPIDKIT_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )

    app_name: str = "RapidKit"
    # An explicit URL takes priority over the individual DB fields.
    database_url: str = Field(default="", repr=False, exclude=True)
    db_type: Literal["sqlite", "postgresql", "mysql"] = "sqlite"
    db_host: str = Field(default="localhost", min_length=1)
    db_port: int | None = Field(default=None, ge=1, le=65535)
    db_name: str | None = Field(default=None, min_length=1)
    db_username: str | None = Field(default=None, min_length=1)
    db_password: SecretStr | None = Field(default=None, repr=False)
    db_query: dict[str, str | list[str]] = Field(default_factory=dict)
    db_pool_enabled: bool = True
    db_pool_size: int = Field(default=5, ge=1)
    db_pool_max_overflow: int = Field(default=10, ge=0)
    db_pool_timeout: float = Field(default=30, gt=0, allow_inf_nan=False)
    db_pool_recycle: int = Field(default=1800, ge=-1)
    db_pool_pre_ping: bool = True
    db_pool_use_lifo: bool = True
    sql_echo: bool = False
    auth_enabled: bool = False
    auth_secret_key: SecretStr | None = Field(default=None, repr=False, exclude=True)
    auth_issuer: str = Field(default="rapidkit", min_length=1)
    auth_audience: str = Field(default="rapidkit-api", min_length=1)
    auth_token_expire_minutes: int = Field(default=30, ge=1, le=10080)
    users_enabled: bool = False
    permissions_enabled: bool = False
    ownership_enabled: bool = False
    admin_enabled: bool = False
    worker_poll_seconds: float = Field(default=1, gt=0)
    task_timeout_seconds: float = Field(default=60, gt=0)
    task_lease_seconds: float = Field(default=90, gt=0)

    @field_validator("db_type", mode="before")
    @classmethod
    def normalize_db_type(cls, value):
        if isinstance(value, str):
            value = value.strip().lower()
            return "postgresql" if value == "postgres" else value
        return value

    @model_validator(mode="after")
    def validate_settings(self):
        if self.task_lease_seconds <= self.task_timeout_seconds:
            raise ValueError("task_lease_seconds must exceed task_timeout_seconds")
        if self.users_enabled and not self.auth_enabled:
            raise ValueError("users_enabled requires auth_enabled")
        if self.permissions_enabled and not self.users_enabled:
            raise ValueError("permissions_enabled requires users_enabled")
        if self.ownership_enabled and not self.users_enabled:
            raise ValueError("ownership_enabled requires users_enabled")
        if self.admin_enabled and not self.users_enabled:
            raise ValueError("admin_enabled requires users_enabled")
        if self.auth_enabled and self.auth_secret_key is None:
            raise ValueError("auth_secret_key is required when authentication is enabled")
        if self.auth_secret_key is not None:
            secret = self.auth_secret_key.get_secret_value()
            if len(secret.encode("utf-8")) < 32 or not secret.strip():
                raise ValueError("auth_secret_key must contain at least 32 UTF-8 bytes")
        if not self.auth_issuer.strip() or not self.auth_audience.strip():
            raise ValueError("auth_issuer and auth_audience must not be blank")
        if self.database_url.strip():
            return self

        if self.db_type == "sqlite":
            url = URL.create(
                "sqlite+aiosqlite", database=self.db_name or "./rapidkit.db", query=self.db_query
            )
        else:
            if not self.db_name or not self.db_name.strip():
                raise ValueError("db_name is required for PostgreSQL/MySQL")
            if not self.db_username or not self.db_username.strip():
                raise ValueError("db_username is required for PostgreSQL/MySQL")
            driver, default_port = {
                "postgresql": ("postgresql+asyncpg", 5432),
                "mysql": ("mysql+aiomysql", 3306),
            }[self.db_type]
            url = URL.create(
                driver,
                username=self.db_username,
                password=self.db_password.get_secret_value()
                if self.db_password is not None
                else None,
                host=self.db_host,
                port=self.db_port if self.db_port is not None else default_port,
                database=self.db_name,
                query=self.db_query,
            )
        # URL.create handles escaping credentials; str(url) would mask the password.
        self.database_url = url.render_as_string(hide_password=False)
        return self
