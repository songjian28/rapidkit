from sqlalchemy import update
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models import Order, Product
from app.schemas import OrderCreate
from rapidkit.api import BusinessError
from rapidkit.db import Repository
from rapidkit.ownership import audit_values
from rapidkit.tasks import enqueue


async def create_order(session: AsyncSession, data: OrderCreate) -> Order:
    async with session.begin():
        # Atomic conditional UPDATE prevents concurrent overselling. Read price after
        # obtaining the write lock so the order uses the locked product's price.
        result = await session.exec(
            update(Product)
            .where(Product.id == data.product_id, Product.stock >= data.quantity)
            .values(stock=Product.stock - data.quantity, **audit_values(Product, session))
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            raise BusinessError("商品不存在或库存不足", code="stock_unavailable", status_code=409)
        product = await session.get(Product, data.product_id)
        task = await enqueue(session, "orders.receipt", {})
        order = await Repository(Order, session).add(
            Order(
                product_id=product.id,
                quantity=data.quantity,
                total_cents=product.price_cents * data.quantity,
                task_id=task.id,
            )
        )
        # Replace the JSON object so SQLAlchemy tracks the payload update.
        task.payload = {"order_id": order.id}
    return order
