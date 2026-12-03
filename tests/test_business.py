import asyncio

import pytest
from sqlmodel import select

from app.models import Order, Product, Receipt
from app.schemas import OrderCreate
from app.services import create_order
from app.tasks import registry
from rapidkit import Repository, Settings
from rapidkit.api import BusinessError
from rapidkit.tasks import Task, Worker


async def test_product_crud_and_validation(client):
    response = await client.post("/products", json={"name": "键盘", "price_cents": 100, "stock": 3})
    assert response.status_code == 201
    product_id = response.json()["id"]
    assert response.headers["x-request-id"]
    page = (await client.get("/products?offset=0&limit=1")).json()
    assert page["total"] == 1 and len(page["items"]) == 1
    response = await client.put(
        f"/products/{product_id}", json={"name": "键盘二代", "price_cents": 200, "stock": 4}
    )
    assert response.json()["price_cents"] == 200
    assert (await client.get("/products?limit=101")).status_code == 422
    assert (
        await client.post("/products", json={"name": "", "price_cents": -1, "stock": -1})
    ).status_code == 422
    assert (await client.delete(f"/products/{product_id}")).status_code == 204
    assert (await client.get(f"/products/{product_id}")).status_code == 404


async def test_order_to_persistent_task_and_receipt(client, database):
    product = (
        await client.post("/products", json={"name": "键盘", "price_cents": 19900, "stock": 10})
    ).json()
    response = await client.post("/orders", json={"product_id": product["id"], "quantity": 2})
    assert response.status_code == 201
    order = response.json()
    assert order["total_cents"] == 39800
    assert (await client.get(f"/products/{product['id']}")).json()["stock"] == 8
    task_url = f"/tasks/{order['task_id']}"
    assert (await client.get(task_url)).json()["status"] == "queued"
    assert await Worker(database, registry, Settings()).run_once()
    task = (await client.get(task_url)).json()
    assert task["status"] == "succeeded" and task["attempts"] == 1
    assert (await client.get(f"/orders/{order['id']}/receipt")).status_code == 200
    assert (await client.delete(f"/products/{product['id']}")).status_code == 409

    # Redelivery of the same job must not duplicate its business effect.
    async with database.transaction() as session:
        job = await session.get(Task, order["task_id"])
        job.status = "queued"
    assert await Worker(database, registry, Settings()).run_once()
    async with database.session() as session:
        assert len((await session.exec(select(Receipt))).all()) == 1


async def test_insufficient_stock_changes_nothing(client, database):
    product = (
        await client.post("/products", json={"name": "A", "price_cents": 10, "stock": 1})
    ).json()
    response = await client.post("/orders", json={"product_id": product["id"], "quantity": 2})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "stock_unavailable"
    async with database.session() as session:
        assert (await session.get(Product, product["id"])).stock == 1
        assert not (await session.exec(select(Order))).all()
        assert not (await session.exec(select(Task))).all()


async def test_exception_rolls_back_stock_order_and_task(database, monkeypatch):
    async with database.transaction() as session:
        product = await Repository(Product, session).add(Product(name="A", price_cents=10, stock=5))
        product_id = product.id

    original = Repository.add

    async def fail_after_insert(self, entity):
        await original(self, entity)
        raise RuntimeError("Failure after order and task INSERT")

    monkeypatch.setattr(Repository, "add", fail_after_insert)
    async with database.session() as session:
        with pytest.raises(RuntimeError):
            await create_order(session, OrderCreate(product_id=product_id, quantity=2))
    async with database.session() as session:
        assert (await session.get(Product, product_id)).stock == 5
        assert not (await session.exec(select(Order))).all()
        assert not (await session.exec(select(Task))).all()


async def test_concurrent_orders_do_not_oversell(database):
    async with database.transaction() as session:
        product = await Repository(Product, session).add(Product(name="A", price_cents=10, stock=1))
        product_id = product.id

    async def buy():
        async with database.session() as session:
            try:
                await create_order(session, OrderCreate(product_id=product_id, quantity=1))
                return True
            except BusinessError:
                return False

    assert sorted(await asyncio.gather(buy(), buy())) == [False, True]
    async with database.session() as session:
        assert (await session.get(Product, product_id)).stock == 0
        assert len((await session.exec(select(Order))).all()) == 1
        assert len((await session.exec(select(Task))).all()) == 1


async def test_repository_does_not_commit(database):
    async with database.session() as session:
        await Repository(Product, session).add(Product(name="discard", price_cents=1, stock=1))
    async with database.session() as session:
        assert not (await session.exec(select(Product))).all()


async def test_health_and_openapi(client):
    assert (await client.get("/health/live")).status_code == 200
    assert (await client.get("/health/ready")).status_code == 200
    schema = (await client.get("/openapi.json")).json()
    assert "/orders" in schema["paths"]
