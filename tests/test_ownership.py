from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlmodel import Field

from app.main import create_application
from app.tasks import registry
from rapidkit import Database, DataContext, OwnedModel, Repository, Settings
from rapidkit.models import utc_now
from rapidkit.ownership import DataAccessError
from rapidkit.tasks import Worker
from rapidkit.users.schemas import UserCreate
from rapidkit.users.service import create_user


class Note(OwnedModel, table=True):
    __tablename__ = "ownership_test_notes"
    title: str = Field(max_length=80)


def context(actor="alice", *, admin=False, enabled=True):
    return DataContext(actor_id=actor, ownership_enabled=enabled, is_admin=admin)


@pytest.fixture
async def notes(database):
    saved = {}
    for actor, names in [("alice", ["A1", "A2"]), ("bob", ["B1"]), (None, ["legacy"])]:
        async with database.transaction(
            context=context(actor, enabled=actor is not None)
        ) as session:
            records = await Repository(Note, session).add_many([{"title": name} for name in names])
            saved.update({record.title: record.id for record in records})
    return saved


async def test_audit_and_ownership_are_assigned_by_server(database, monkeypatch):
    created = datetime(2026, 1, 1, tzinfo=UTC)
    modified = datetime(2026, 1, 2, tzinfo=UTC)
    monkeypatch.setattr("rapidkit.ownership.utc_now", lambda: created)
    async with database.transaction(context=context()) as session:
        # Model inputs cannot forge owner or audit metadata; dictionaries reject them.
        record = await Repository(Note, session).add(
            Note(
                title="A",
                owner_id="bob",
                created_by="bob",
                updated_by="bob",
                created_at=datetime(2000, 1, 1, tzinfo=UTC),
            )
        )
        key = record.id
        assert record.owner_id == record.created_by == record.updated_by == "alice"
        assert record.created_at == record.updated_at == created
    monkeypatch.setattr("rapidkit.ownership.utc_now", lambda: modified)
    async with database.transaction(context=context("admin", admin=True)) as session:
        record = await Repository(Note, session).get(key)
        record.title = "Changed directly via ORM"
        record.updated_by = "forged"
    async with database.session(context=context()) as session:
        record = await Repository(Note, session).get(key)
        assert record.created_by == record.owner_id == "alice"
        assert record.updated_by == "admin"
        assert record.created_at == created and record.updated_at == modified
        assert record.created_at.tzinfo == UTC
        assert (
            await Repository(Note, session).count({"created_at": {"gte": created.isoformat()}}) == 1
        )


async def test_all_query_methods_are_scoped_even_with_nested_or(database, notes):
    async with database.session(context=context()) as session:
        repository = Repository(Note, session)
        assert {note.title for note in await repository.find()} == {"A1", "A2"}
        assert await repository.get(notes["B1"]) is None
        assert await repository.get({"title": "B1"}) is None
        assert not await repository.exists({"title": "B1"})
        assert await repository.count() == 2
        rows, total = await repository.page({"or": [{"owner_id": "bob"}, {"title": "A1"}]})
        assert total == 1 and [note.title for note in rows] == ["A1"]
        # A prior direct Session load must not make Repository.get bypass row scoping.
        assert await session.get(Note, notes["B1"]) is not None
        assert await repository.get(notes["B1"]) is None


async def test_bulk_updates_and_allow_all_cannot_escape_owner_scope(database, notes):
    async with database.transaction(context=context()) as session:
        repository = Repository(Note, session)
        assert await repository.update(notes["B1"], {"title": "stolen"}) == 0
        assert (
            await repository.update_many(
                [
                    {"id": notes["A1"], "title": "Changed A1"},
                    {"id": notes["B1"], "title": "stolen"},
                ]
            )
            == 1
        )
        assert (
            await repository.update_many(
                [
                    {
                        "where": {"or": [{"owner_id": "bob"}, {"title": "A2"}]},
                        "data": {"title": "Changed A2"},
                    },
                ],
                by="filters",
            )
            == 1
        )
        assert await repository.update({}, {"title": "My rows"}, allow_all=True) == 2
        assert await repository.delete({}, allow_all=True) == 2
    async with database.session(context=context("admin", admin=True)) as session:
        assert (await Repository(Note, session).get(notes["B1"])).title == "B1"
        assert (await Repository(Note, session).get(notes["legacy"])).owner_id is None
        assert await Repository(Note, session).count() == 2


async def test_model_delete_cannot_bypass_ownership(database, notes):
    async with database.transaction(context=context()) as session:
        foreign = await session.get(Note, notes["B1"])
        assert await Repository(Note, session).delete(foreign) is None
    async with database.session(context=context("bob")) as session:
        assert await Repository(Note, session).get(notes["B1"]) is not None


@pytest.mark.parametrize(
    "field,value",
    [
        ("owner_id", "bob"),
        ("created_by", "bob"),
        ("updated_by", "bob"),
        ("created_at", datetime(2000, 1, 1, tzinfo=UTC)),
        ("updated_at", utc_now()),
    ],
)
async def test_managed_fields_rejected_in_dictionary_writes(database, notes, field, value):
    async with database.session(context=context()) as session:
        repository = Repository(Note, session)
        with pytest.raises(ValueError, match="managed by the server"):
            await repository.add({"title": "forged", field: value})
        with pytest.raises(ValueError, match="managed by the server"):
            await repository.update(notes["A1"], {field: value})
        with pytest.raises(ValueError, match="managed by the server"):
            await repository.update_many(
                [
                    {"id": notes["A1"], "title": "valid"},
                    {"id": notes["A2"], field: value},
                ]
            )
        assert not session.in_transaction()


@pytest.mark.parametrize("field", ["owner_id", "created_by", "created_at", "id"])
async def test_immutable_fields_cannot_be_changed_via_orm(database, notes, field):
    with pytest.raises(DataAccessError):
        async with database.transaction(context=context()) as session:
            record = await Repository(Note, session).get(notes["A1"])
            setattr(
                record,
                field,
                {
                    "owner_id": "bob",
                    "created_by": "bob",
                    "id": 9999,
                    "created_at": datetime(2000, 1, 1, tzinfo=UTC),
                }[field],
            )
    async with database.session(context=context()) as session:
        assert (await Repository(Note, session).get(notes["A1"])).title == "A1"


async def test_direct_orm_write_to_foreign_record_is_rejected(database, notes):
    with pytest.raises(DataAccessError):
        async with database.transaction(context=context()) as session:
            record = await session.get(Note, notes["B1"])
            record.title = "not allowed"


async def test_admin_bypass_and_feature_disabled_compatibility(database, notes):
    async with database.transaction(context=context("admin", admin=True)) as session:
        repository = Repository(Note, session)
        assert await repository.count() == 4
        assert await repository.update(notes["B1"], {"title": "Admin changed"}) == 1
        assert await repository.get(notes["legacy"]) is not None
    async with database.session(context=context("alice", enabled=False)) as session:
        assert await Repository(Note, session).count() == 4


async def test_missing_identity_fails_closed_for_default_scoped_database(database, notes):
    scoped = Database(str(database.engine.url), ownership_enabled=True)
    try:
        async with scoped.session() as session:
            with pytest.raises(DataAccessError):
                await Repository(Note, session).find()
        with pytest.raises(DataAccessError):
            async with scoped.transaction() as session:
                await Repository(Note, session).add({"title": "anonymous"})
    finally:
        await scoped.dispose()


async def test_system_context_preserves_owner_and_audits_system(database):
    async with database.transaction(context=DataContext.system(owner_id="alice")) as session:
        record = await Repository(Note, session).add({"title": "Worker output"})
        key = record.id
    async with database.session(context=context()) as session:
        record = await Repository(Note, session).get(key)
        assert record.owner_id == "alice" and record.created_by == "system"


async def test_rollback_removes_audited_batch_writes(database):
    with pytest.raises(RuntimeError):
        async with database.transaction(context=context()) as session:
            await Repository(Note, session).add_many([{"title": "A"}, {"title": "B"}])
            raise RuntimeError("Abort transaction")
    async with database.session(context=context()) as session:
        assert await Repository(Note, session).count() == 0


async def test_end_to_end_order_task_and_receipt_isolation(database):
    settings = Settings(
        auth_enabled=True,
        auth_secret_key="ownership-tests-only-secret-" * 3,
        users_enabled=True,
        ownership_enabled=True,
    )
    async with database.transaction() as session:
        for name, admin in [("admin", True), ("alice", False), ("bobby", False)]:
            await create_user(
                session, UserCreate(username=name, password="test-password-12345"), superuser=admin
            )
    app = create_application(settings, database=database)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            auth = {}
            for name in ("admin", "alice", "bobby"):
                response = await client.post(
                    "/auth/login", json={"username": name, "password": "test-password-12345"}
                )
                assert response.status_code == 200, response.text
                auth[name] = {"Authorization": "Bearer " + response.json()["access_token"]}
            product = (
                await client.post(
                    "/products",
                    headers=auth["admin"],
                    json={"name": "Shared", "price_cents": 100, "stock": 10},
                )
            ).json()
            assert (await client.get("/products", headers=auth["alice"])).json()["total"] == 1
            orders = {}
            for name in ("alice", "bobby"):
                response = await client.post(
                    "/orders", headers=auth[name], json={"product_id": product["id"], "quantity": 1}
                )
                assert response.status_code == 201, response.text
                orders[name] = response.json()
                assert orders[name]["owner_id"] == orders[name]["created_by"]
                page = (await client.get("/orders", headers=auth[name])).json()
                assert page["total"] == 1
            scoped_worker = Database(str(database.engine.url), ownership_enabled=True)
            try:
                worker = Worker(scoped_worker, registry, settings)
                assert await worker.run_once() and await worker.run_once()
            finally:
                await scoped_worker.dispose()
            for name, other in [("alice", "bobby"), ("bobby", "alice")]:
                for path in (
                    f"/orders/{orders[other]['id']}",
                    f"/orders/{orders[other]['id']}/receipt",
                    f"/tasks/{orders[other]['task_id']}",
                ):
                    assert (await client.get(path, headers=auth[name])).status_code == 404
                    assert (await client.get(path, headers=auth["admin"])).status_code == 200
                receipt = (
                    await client.get(f"/orders/{orders[name]['id']}/receipt", headers=auth[name])
                ).json()
                assert receipt["owner_id"] == orders[name]["owner_id"]
                assert receipt["created_by"] == "system"
            assert (await client.get("/orders", headers=auth["admin"])).json()["total"] == 2


def test_ownership_config_requires_users():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(ownership_enabled=True)
