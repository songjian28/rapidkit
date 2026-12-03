"""Database-backed, at-least-once task queue with bounded execution and leases."""

import asyncio
import inspect
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, Column, and_, or_, update
from sqlmodel import Field, select
from sqlmodel.ext.asyncio.session import AsyncSession

from rapidkit.config import Settings
from rapidkit.db import Database
from rapidkit.models import OwnershipFields
from rapidkit.ownership import DataContext

logger = logging.getLogger("rapidkit.tasks")
Handler = Callable[["TaskContext", dict[str, Any]], Awaitable[dict[str, Any] | None]]


class Task(OwnershipFields, table=True):
    __tablename__ = "rapidkit_tasks"

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True, max_length=32)
    name: str = Field(index=True, max_length=200)
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    status: str = Field(default="queued", index=True, max_length=16)
    attempts: int = 0
    max_attempts: int = 3
    available_at: float = Field(default_factory=time.time, index=True)
    lease_until: float | None = None
    lease_token: str | None = Field(default=None, max_length=32)
    result: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    last_error: str | None = Field(default=None, max_length=2000)
    created_at: float = Field(default_factory=time.time)
    finished_at: float | None = None


class TaskRegistry:
    def __init__(self):
        self.handlers: dict[str, Handler] = {}

    def task(self, name: str):
        def register(handler: Handler):
            if name in self.handlers:
                raise ValueError(f"Duplicate task: {name}")
            if not inspect.iscoroutinefunction(handler):
                raise TypeError("Task handlers must be async functions")
            self.handlers[name] = handler
            return handler

        return register


class TaskContext:
    def __init__(self, task_id: str, database: Database, owner_id: str | None = None):
        self.task_id = task_id
        self.database = database
        self.owner_id = owner_id

    def transaction(self):
        """Trusted worker scope; preserve the submitter as owner, audit as system."""
        return self.database.transaction(context=DataContext.system(owner_id=self.owner_id))


async def enqueue(
    session: AsyncSession,
    name: str,
    payload: dict[str, Any],
    *,
    max_attempts: int = 3,
    delay_seconds: float = 0,
) -> Task:
    """Insert in the caller's transaction; never publish or commit separately."""
    if max_attempts < 1 or delay_seconds < 0:
        raise ValueError("max_attempts >= 1 and delay_seconds >= 0 required")
    task = Task(
        name=name,
        payload=payload,
        max_attempts=max_attempts,
        available_at=time.time() + delay_seconds,
    )
    session.add(task)
    await session.flush()
    return task


class Worker:
    """Each operation owns a session. A token fences acknowledgments after lease expiry.

    Handlers must be idempotent: a crash after an external effect can cause redelivery.
    Timeout cancellation is cooperative; CPU-bound work belongs in another process.
    """

    def __init__(self, database: Database, registry: TaskRegistry, settings: Settings):
        self.database = database
        self.registry = registry
        self.settings = settings

    async def claim(self) -> Task | None:
        now = time.time()
        eligible = or_(
            and_(Task.status == "queued", Task.available_at <= now),
            and_(Task.status == "running", Task.lease_until <= now),
        )
        async with self.database.transaction() as session:
            await session.exec(
                update(Task)
                .where(
                    Task.status == "running",
                    Task.lease_until <= now,
                    Task.attempts >= Task.max_attempts,
                )
                .values(
                    status="failed",
                    finished_at=now,
                    lease_until=None,
                    lease_token=None,
                    last_error="Worker lease expired on final attempt",
                )
            )

        # Read candidates outside the write transaction; claiming uses compare-and-swap.
        async with self.database.session() as session:
            candidates = (
                await session.exec(
                    select(Task.id)
                    .where(eligible, Task.attempts < Task.max_attempts)
                    .order_by(Task.available_at, Task.id)
                    .limit(16)
                )
            ).all()

        for task_id in candidates:
            token = uuid4().hex
            async with self.database.transaction() as session:
                result = await session.exec(
                    update(Task)
                    .where(Task.id == task_id, eligible, Task.attempts < Task.max_attempts)
                    .values(
                        status="running",
                        attempts=Task.attempts + 1,
                        lease_until=time.time() + self.settings.task_lease_seconds,
                        lease_token=token,
                    )
                    .execution_options(synchronize_session=False)
                )
                claimed = await session.get(Task, task_id) if result.rowcount == 1 else None
            if claimed is not None:
                return claimed
        return None

    async def _finish(self, task: Task, **values) -> None:
        async with self.database.transaction() as session:
            await session.exec(
                update(Task)
                .where(
                    Task.id == task.id,
                    Task.status == "running",
                    Task.lease_token == task.lease_token,
                )
                .values(**values, lease_until=None, lease_token=None)
            )

    async def run_once(self) -> bool:
        task = await self.claim()
        if task is None:
            return False
        try:
            handler = self.registry.handlers[task.name]
            async with asyncio.timeout(self.settings.task_timeout_seconds):
                result = await handler(
                    TaskContext(task.id, self.database, task.owner_id), task.payload
                )
            await self._finish(
                task, status="succeeded", result=result, last_error=None, finished_at=time.time()
            )
        except Exception as error:
            logger.exception(
                "Task failed id=%s name=%s attempt=%s", task.id, task.name, task.attempts
            )
            terminal = task.attempts >= task.max_attempts
            await self._finish(
                task,
                status="failed" if terminal else "queued",
                last_error=f"{type(error).__name__}: {error}"[:2000],
                available_at=time.time() + min(2 ** min(task.attempts, 9), 300),
                finished_at=time.time() if terminal else None,
            )
        return True

    async def run(self) -> None:
        logger.info("Worker ready; polling every %ss", self.settings.worker_poll_seconds)
        while True:
            try:
                if await self.run_once():
                    continue
            except Exception:
                logger.exception("Worker polling failed; retrying")
            await asyncio.sleep(self.settings.worker_poll_seconds)
