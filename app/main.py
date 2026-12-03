from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.exc import IntegrityError
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models import Order, Product, Receipt
from app.schemas import (
    OrderCreate,
    OrderRead,
    ProductCreate,
    ProductRead,
    ProductUpdate,
    TaskRead,
)
from app.services import create_order
from rapidkit import Repository, create_app
from rapidkit.api import BusinessError, Page, get_session
from rapidkit.permissions import permissions
from rapidkit.tasks import Task

router = APIRouter()
Session = Annotated[AsyncSession, Depends(get_session)]


@router.post("/products", response_model=ProductRead, status_code=201, tags=["products"])
@permissions("products:write")
async def add_product(data: ProductCreate, session: Session):
    async with session.begin():
        return await Repository(Product, session).add(data.model_dump())


@router.get("/products", response_model=Page[ProductRead], tags=["products"])
@permissions("products:read")
async def list_products(
    session: Session, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)
):
    items, total = await Repository(Product, session).page(offset=offset, limit=limit)
    return {"items": items, "total": total, "offset": offset, "limit": limit}


@router.get("/products/{product_id}", response_model=ProductRead, tags=["products"])
@permissions("products:read")
async def get_product(product_id: int, session: Session):
    product = await session.get(Product, product_id)
    if product is None:
        raise BusinessError("商品不存在", code="not_found", status_code=404)
    return product


@router.put("/products/{product_id}", response_model=ProductRead, tags=["products"])
@permissions("products:write")
async def replace_product(product_id: int, data: ProductUpdate, session: Session):
    async with session.begin():
        product = await get_product(product_id, session)
        product.sqlmodel_update(data.model_dump())
        await session.flush()
    return product


@router.delete("/products/{product_id}", status_code=204, tags=["products"])
@permissions("products:write")
async def delete_product(product_id: int, session: Session):
    try:
        async with session.begin():
            product = await get_product(product_id, session)
            await Repository(Product, session).delete(product)
    except IntegrityError as error:
        raise BusinessError("商品已被订单引用", code="product_in_use", status_code=409) from error
    return Response(status_code=204)


@router.post("/orders", response_model=OrderRead, status_code=201, tags=["orders"])
@permissions("orders:write")
async def add_order(data: OrderCreate, session: Session):
    return await create_order(session, data)


@router.get("/orders/{order_id}", response_model=OrderRead, tags=["orders"])
@permissions("orders:read")
async def get_order(order_id: int, session: Session):
    order = await Repository(Order, session).get(order_id)
    if order is None:
        raise BusinessError("订单不存在", code="not_found", status_code=404)
    return order


@router.get("/orders/{order_id}/receipt", tags=["orders"])
@permissions("orders:read")
async def get_receipt(order_id: int, session: Session) -> Receipt:
    receipt = await Repository(Receipt, session).get(order_id)
    if receipt is None:
        raise BusinessError("回执尚未生成或订单不存在", code="not_found", status_code=404)
    return receipt


@router.get("/tasks/{task_id}", response_model=TaskRead, tags=["tasks"])
@permissions("tasks:read")
async def get_task(task_id: str, session: Session):
    task = await Repository(Task, session).get(task_id)
    if task is None:
        raise BusinessError("任务不存在", code="not_found", status_code=404)
    return task


@router.get("/orders", response_model=Page[OrderRead], tags=["orders"])
@permissions("orders:read")
async def list_orders(
    session: Session, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)
):
    items, total = await Repository(Order, session).page(offset=offset, limit=limit)
    return {"items": items, "total": total, "offset": offset, "limit": limit}


@router.get("/tasks", response_model=Page[TaskRead], tags=["tasks"])
@permissions("tasks:read")
async def list_tasks(
    session: Session,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    status: Literal["queued", "running", "succeeded", "failed"] | None = None,
):
    filters = {"status": status} if status is not None else None
    items, total = await Repository(Task, session).page(filters, offset=offset, limit=limit)
    return {"items": items, "total": total, "offset": offset, "limit": limit}


def create_application(settings=None, *, database=None):
    application = create_app(settings, database=database)
    application.include_router(router)
    from app.admin import register_modules

    register_modules(application)
    return application


app = create_application()
