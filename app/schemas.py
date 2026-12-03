from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ReadModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AuditRead(ReadModel):
    created_by: str | None
    updated_by: str | None
    created_at: datetime
    updated_at: datetime


class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    price_cents: int = Field(ge=0)
    stock: int = Field(ge=0)


class ProductRead(AuditRead):
    id: int
    name: str
    price_cents: int
    stock: int


class ProductUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    price_cents: int = Field(ge=0)
    stock: int = Field(ge=0)


class OrderCreate(BaseModel):
    product_id: int = Field(gt=0)
    quantity: int = Field(gt=0, le=10000)


class OrderRead(AuditRead):
    id: int
    product_id: int
    quantity: int
    total_cents: int
    task_id: str
    owner_id: str | None


class TaskRead(ReadModel):
    id: str
    name: str
    status: str
    attempts: int
    max_attempts: int
    result: dict | None
    created_at: float
    finished_at: float | None
    owner_id: str | None
