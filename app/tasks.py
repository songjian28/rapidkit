from app.models import Order, Receipt
from rapidkit.tasks import TaskContext, TaskRegistry

registry = TaskRegistry()


@registry.task("orders.receipt")
async def create_receipt(context: TaskContext, payload: dict) -> dict:
    order_id = payload["order_id"]
    async with context.transaction() as session:
        receipt = await session.get(Receipt, order_id)
        if receipt is None:
            order = await session.get(Order, order_id)
            if order is None:
                raise ValueError(f"Order {order_id} does not exist")
            session.add(Receipt(order_id=order_id, message=f"订单 {order_id} 已处理"))
    return {"order_id": order_id, "receipt_created": True}
