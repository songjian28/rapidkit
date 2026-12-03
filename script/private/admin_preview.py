"""Disposable local UI preview. The password is read silently, never persisted."""

import asyncio
import secrets
import tempfile
from getpass import getpass
from pathlib import Path

import uvicorn
from sqlmodel import SQLModel

from app.main import create_application
from app.models import Order, Product
from rapidkit import DataContext, Database, Repository, Settings
from rapidkit.tasks import Task
from rapidkit.users.models import Role, UserRole
from rapidkit.users.schemas import UserCreate
from rapidkit.users.service import create_user


async def prepare(settings, password):
    database = Database.from_settings(settings)
    async with database.engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all)
    async with database.transaction() as session:
        admin = await create_user(
            session,
            UserCreate(username="admin", password=password, display_name="控制台管理员"),
            superuser=True,
        )
        reader = await create_user(
            session, UserCreate(username="reader", password=password, display_name="只读成员")
        )
        role = await Repository(Role, session).add(
            {
                "name": "reader",
                "description": "查看商品和订单",
                "permissions": ["products:read", "orders:read", "tasks:read"],
            }
        )
        session.add(UserRole(user_id=reader.id, role_id=role.id))
    async with database.transaction(
        context=DataContext(actor_id=admin.id, is_admin=True, ownership_enabled=True)
    ) as session:
        products = await Repository(Product, session).add_many(
            [
                {"name": name, "price_cents": price, "stock": stock}
                for name, price, stock in [
                    ("机械键盘 · 雾松绿", 39900, 48),
                    ("无线鼠标 · 石墨灰", 19900, 126),
                    ("桌面收纳套装", 12900, 32),
                    ("USB-C 多功能扩展坞", 25900, 64),
                ]
            ]
        )
        tasks = await Repository(Task, session).add_many(
            [
                {"name": "orders.receipt", "status": status, "attempts": attempts}
                for status, attempts in [("succeeded", 1), ("queued", 0), ("failed", 3)]
            ]
        )
        await Repository(Order, session).add_many(
            [
                {
                    "product_id": products[0].id,
                    "quantity": 1,
                    "total_cents": products[0].price_cents,
                    "task_id": task.id,
                }
                for task in tasks
            ]
        )
    await database.dispose()


if __name__ == "__main__":
    password = getpass("Disposable preview password: ")
    with tempfile.TemporaryDirectory(prefix="rapidkit-admin-preview-") as temporary:
        assert Path(temporary).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
        settings = Settings(
            _env_file=None,
            app_name="RapidKit 工作空间",
            database_url=f"sqlite+aiosqlite:///{(Path(temporary) / 'preview.db').as_posix()}",
            auth_enabled=True,
            auth_secret_key=secrets.token_urlsafe(32),
            users_enabled=True,
            permissions_enabled=True,
            ownership_enabled=True,
            admin_enabled=True,
        )
        asyncio.run(prepare(settings, password))
        print("Preview ready: http://127.0.0.1:8765/admin", flush=True)
        uvicorn.run(create_application(settings), host="127.0.0.1", port=8765, log_level="warning")
