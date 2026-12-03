from sqlmodel import Field

from rapidkit.models import AuditFields, BaseModel, OwnedModel, OwnershipFields


class Product(BaseModel, table=True):
    __tablename__ = "products"

    name: str = Field(max_length=120)
    price_cents: int
    stock: int


class Order(OwnedModel, table=True):
    __tablename__ = "orders"

    product_id: int = Field(foreign_key="products.id", index=True)
    quantity: int
    total_cents: int
    task_id: str = Field(foreign_key="rapidkit_tasks.id", max_length=32)


class Receipt(AuditFields, OwnershipFields, table=True):
    """Idempotent example task output: at most one receipt per order."""

    __tablename__ = "receipts"

    order_id: int = Field(primary_key=True, foreign_key="orders.id")
    message: str = Field(max_length=500)
