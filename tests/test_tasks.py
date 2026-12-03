import asyncio
import time

import pytest
from pydantic import ValidationError

from rapidkit import Settings
from rapidkit.tasks import Task, TaskRegistry, Worker, enqueue


async def test_failed_task_retries_then_succeeds(database):
    registry = TaskRegistry()
    calls = []

    @registry.task("retry")
    async def retry(context, payload):
        calls.append(context.task_id)
        if len(calls) == 1:
            raise ValueError("temporary failure")
        return {"ok": True}

    async with database.transaction() as session:
        job = await enqueue(session, "retry", {})
    worker = Worker(database, registry, Settings())
    assert await worker.run_once()
    async with database.transaction() as session:
        persisted = await session.get(Task, job.id)
        assert persisted.status == "queued" and persisted.attempts == 1
        assert persisted.available_at > time.time()
        assert "temporary failure" in persisted.last_error
        persisted.available_at = 0
    assert await worker.run_once()
    async with database.session() as session:
        persisted = await session.get(Task, job.id)
        assert persisted.status == "succeeded" and persisted.attempts == 2
        assert persisted.last_error is None
    assert not await worker.run_once()


async def test_unknown_handler_exhausts_attempts(database):
    async with database.transaction() as session:
        task = await enqueue(session, "missing", {}, max_attempts=1)
    assert await Worker(database, TaskRegistry(), Settings()).run_once()
    async with database.session() as session:
        task = await session.get(Task, task.id)
        assert task.status == "failed" and task.attempts == 1
        assert task.finished_at is not None


async def test_only_one_worker_claims_each_job(database):
    async with database.transaction() as session:
        job = await enqueue(session, "echo", {})
    workers = [Worker(database, TaskRegistry(), Settings()) for _ in range(2)]
    claims = await asyncio.gather(*(worker.claim() for worker in workers))
    assert len([claim for claim in claims if claim is not None]) == 1
    async with database.session() as session:
        task = await session.get(Task, job.id)
        assert task.attempts == 1


async def test_lease_recovery_fences_stale_worker(database):
    async with database.transaction() as session:
        job = await enqueue(session, "echo", {})
    worker = Worker(database, TaskRegistry(), Settings())
    old_claim = await worker.claim()
    async with database.transaction() as session:
        task = await session.get(Task, job.id)
        task.lease_until = 0
    new_claim = await worker.claim()
    assert new_claim.attempts == 2
    assert new_claim.lease_token != old_claim.lease_token
    await worker._finish(old_claim, status="succeeded")
    async with database.session() as session:
        task = await session.get(Task, job.id)
        assert task.status == "running" and task.lease_token == new_claim.lease_token
    await worker._finish(new_claim, status="succeeded")


async def test_final_expired_lease_becomes_failed(database):
    async with database.transaction() as session:
        job = await enqueue(session, "echo", {}, max_attempts=1)
    worker = Worker(database, TaskRegistry(), Settings())
    await worker.claim()
    async with database.transaction() as session:
        task = await session.get(Task, job.id)
        task.lease_until = 0
    assert await worker.claim() is None
    async with database.session() as session:
        assert (await session.get(Task, job.id)).status == "failed"


async def test_task_timeout(database):
    registry = TaskRegistry()

    @registry.task("slow")
    async def slow(context, payload):
        await asyncio.Event().wait()

    async with database.transaction() as session:
        job = await enqueue(session, "slow", {}, max_attempts=1)
    settings = Settings(task_timeout_seconds=0.01, task_lease_seconds=1)
    await Worker(database, registry, settings).run_once()
    async with database.session() as session:
        job = await session.get(Task, job.id)
        assert job.status == "failed" and "TimeoutError" in job.last_error


async def test_enqueue_rollback_is_invisible_to_worker(database):
    async with database.session() as session:
        await enqueue(session, "echo", {})
    assert not await Worker(database, TaskRegistry(), Settings()).run_once()


def test_settings_and_registry_validation():
    with pytest.raises(ValidationError):
        Settings(task_timeout_seconds=90, task_lease_seconds=60)
    registry = TaskRegistry()
    with pytest.raises(TypeError):
        registry.task("sync")(lambda context, payload: {})
