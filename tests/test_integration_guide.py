"""Exercise the documentation example in its own generated application."""

from pathlib import Path
import subprocess
import sys
import textwrap


def test_documented_notes_project(tmp_path):
    root = Path(__file__).resolve().parents[1]
    script = textwrap.dedent("""
        import asyncio
        import os
        from pathlib import Path
        import shutil
        import sys

        from rapidkit.cli import scaffold

        target = Path.cwd() / "notes-project"
        scaffold(target)
        shutil.copyfile(Path(sys.argv[1]), target / "app/main.py")
        (target / "migrations/env.py").write_text(
            "from app.main import Note\\nfrom rapidkit.migrations import run\\nrun()\\n", encoding="utf-8"
        )
        os.chdir(target)
        sys.path.insert(0, str(target))
        os.environ.update({
            "RAPIDKIT_DATABASE_URL": "sqlite+aiosqlite:///./notes.db",
            "RAPIDKIT_AUTH_ENABLED": "true",
            "RAPIDKIT_AUTH_SECRET_KEY": "integration-guide-test-only-" * 3,
            "RAPIDKIT_USERS_ENABLED": "true",
            "RAPIDKIT_PERMISSIONS_ENABLED": "true",
            "RAPIDKIT_OWNERSHIP_ENABLED": "true",
            "RAPIDKIT_ADMIN_ENABLED": "true",
        })
        from alembic import command
        from alembic.config import Config
        config = Config("alembic.ini")
        command.revision(config, message="initial_notes", autogenerate=True)
        command.upgrade(config, "head")
        command.check(config)

        from app.main import app, Note, registry
        from httpx import ASGITransport, AsyncClient
        from rapidkit import DataContext, Repository
        from rapidkit.tasks import Task, Worker, enqueue
        from rapidkit.users.schemas import UserCreate
        from rapidkit.users.service import create_user

        async def main():
            database = app.state.database
            async with database.transaction() as session:
                admin = await create_user(session, UserCreate(username="admin", password="guide-test-password"), superuser=True)
                alice = await create_user(session, UserCreate(username="alice", password="guide-test-password"))
                bob = await create_user(session, UserCreate(username="bob", password="guide-test-password"))
            async with app.router.lifespan_context(app):
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                    async def login(username):
                        response = await client.post("/auth/login", json={"username": username, "password": "guide-test-password"})
                        assert response.status_code == 200, response.text
                        return {"Authorization": "Bearer " + response.json()["access_token"]}

                    assert (await client.get("/health/ready")).status_code == 200
                    assert (await client.get("/admin")).status_code == 200
                    assert (await client.get("/notes")).status_code == 401
                    ah, uh, bh = await login("admin"), await login("alice"), await login("bob")
                    assert (await client.post("/notes", headers=uh, json={"title": "Denied"})).status_code == 403
                    role = await client.post("/roles", headers=ah, json={"name": "note-editor", "permissions": ["notes:read", "notes:write"]})
                    assert role.status_code == 201, role.text
                    for user in [alice, bob]:
                        response = await client.put(f"/users/{user.id}/roles", headers=ah, json={"role_ids": [role.json()["id"]]})
                        assert response.status_code == 200, response.text
                    manifest = (await client.get("/admin/api/modules", headers=uh)).json()
                    assert [m["key"] for m in manifest["modules"]] == ["notes"]
                    response = await client.post("/notes", headers=uh, json={"title": "First note", "body": "A task-backed summary"})
                    assert response.status_code == 201, response.text
                    note = response.json()
                    assert note["owner_id"] == alice.id and note["created_by"] == alice.id
                    path = "/notes/" + str(note["id"])
                    assert (await client.get(path + "/summary", headers=uh)).status_code == 404
                    assert (await client.get("/notes", headers=bh)).json()["total"] == 0
                    assert (await client.get(path, headers=bh)).status_code == 404
                    assert (await client.patch(path, headers=bh, json={"title": "Other"})).status_code == 404
                    assert (await client.delete(path, headers=bh)).status_code == 404
                    worker = Worker(database, registry, app.state.settings)
                    assert await worker.run_once()
                    assert (await client.get(path + "/summary", headers=uh)).json()["summary"] == "A task-backed summary"
                    response = await client.patch(path, headers=uh, json={"body": "Updated body"})
                    assert response.status_code == 200, response.text
                    assert response.json()["summary"] is None
                    assert (await client.patch(path, headers=uh, json={})).status_code == 422
                    assert await worker.run_once()
                    assert (await client.get(path + "/summary", headers=uh)).json()["summary"] == "Updated body"
                    context = DataContext(actor_id=alice.id, ownership_enabled=True)
                    try:
                        async with database.transaction(context=context) as session:
                            row = await Repository(Note, session).add({"title": "Rollback"})
                            await enqueue(session, "notes.summary", {"note_id": row.id})
                            raise RuntimeError("rollback check")
                    except RuntimeError:
                        pass
                    async with database.session(context=context) as session:
                        assert await Repository(Note, session).count() == 1
                        assert await Repository(Task, session).count() == 2
                    assert (await client.delete(path, headers=uh)).status_code == 204
                    assert (await client.get("/notes", headers=uh)).json()["total"] == 0

        asyncio.run(main())
        print("PASS: guide migration, auth, RBAC, CRUD, task, ownership and rollback")
    """)
    result = subprocess.run(
        [sys.executable, "-c", script, str(root / "docs/examples/notes_main.py")],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
