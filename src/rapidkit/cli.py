import argparse
import asyncio
import importlib
import json
import logging
from pathlib import Path
from textwrap import dedent

from rapidkit import __version__
from rapidkit.config import Settings
from rapidkit.db import Database
from rapidkit.tasks import Worker


def scaffold(target: Path) -> None:
    """Generate a minimal application depending on the installed core package."""
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError("Target must be a new or empty directory")
    files = {
        "pyproject.toml": """
            [project]
            name = "rapidkit-app"
            version = "0.1.0"
            requires-python = ">=3.12"
            dependencies = ["rapidkit-orm>=0.1,<0.2"]
        """,
        "app/__init__.py": "",
        "app/main.py": """
            from rapidkit import create_app
            app = create_app()
        """,
        "app/models.py": "# Define SQLModel table models here.\n",
        "app/tasks.py": """
            from rapidkit.tasks import TaskRegistry
            registry = TaskRegistry()

            @registry.task("example.echo")
            async def echo(context, payload):
                return payload
        """,
        "migrations/env.py": """
            from app import models
            from rapidkit.migrations import run
            run()
        """,
        "alembic.ini": """
            [alembic]
            script_location = %(here)s/migrations
            prepend_sys_path = .
            path_separator = os
        """,
        "migrations/script.py.mako": '''
            """${message}"""
            from alembic import op
            import sqlalchemy as sa
            import sqlmodel
            ${imports if imports else ""}
            revision = ${repr(up_revision)}
            down_revision = ${repr(down_revision)}
            branch_labels = ${repr(branch_labels)}
            depends_on = ${repr(depends_on)}

            def upgrade():
                ${upgrades if upgrades else "pass"}

            def downgrade():
                ${downgrades if downgrades else "pass"}
        ''',
        ".env.example": """
            # sqlite / postgresql (alias: postgres) / mysql
            RAPIDKIT_DB_TYPE=sqlite
            RAPIDKIT_DB_NAME=./app.db
            # PostgreSQL/MySQL: set a database name above, then configure:
            # RAPIDKIT_DB_HOST=localhost
            # RAPIDKIT_DB_PORT=5432
            # RAPIDKIT_DB_USERNAME=app
            # RAPIDKIT_DB_PASSWORD='your-password'
            # RAPIDKIT_DB_QUERY='{"charset":"utf8mb4"}'
            # Optional full URL override (takes priority):
            # RAPIDKIT_DATABASE_URL=sqlite+aiosqlite:///./app.db
            RAPIDKIT_DB_POOL_ENABLED=true
            RAPIDKIT_DB_POOL_SIZE=5
            RAPIDKIT_DB_POOL_MAX_OVERFLOW=10
            RAPIDKIT_DB_POOL_TIMEOUT=30
            RAPIDKIT_DB_POOL_RECYCLE=1800
            RAPIDKIT_DB_POOL_PRE_PING=true
            RAPIDKIT_DB_POOL_USE_LIFO=true
            RAPIDKIT_AUTH_ENABLED=false
            # Required when enabled: generate a random secret of at least 32 bytes.
            # RAPIDKIT_AUTH_SECRET_KEY='replace-with-a-random-secret'
            RAPIDKIT_AUTH_ISSUER=rapidkit
            RAPIDKIT_AUTH_AUDIENCE=rapidkit-api
            RAPIDKIT_AUTH_TOKEN_EXPIRE_MINUTES=30
            RAPIDKIT_USERS_ENABLED=false
            RAPIDKIT_PERMISSIONS_ENABLED=false
            RAPIDKIT_OWNERSHIP_ENABLED=false
            RAPIDKIT_ADMIN_ENABLED=false
        """,
        ".gitignore": ".venv/\n.env\n*.db\n*.db-*\n__pycache__/\n",
        "README.md": """
            # New RapidKit project

            Install the generated project's dependencies from PyPI:

            ```bash
            uv sync
            cp .env.example .env
            uv run alembic revision --autogenerate -m initial
            uv run alembic upgrade head
            uv run uvicorn app.main:app --reload
            ```

            In another terminal, start the worker:

            ```bash
            uv run rapidkit worker --registry app.tasks:registry
            ```

            Add models to app/models.py, then generate and review migrations.
            Enqueue using rapidkit.tasks.enqueue inside a database transaction.
        """,
    }
    checkout = Path(__file__).resolve().parents[2]
    if (checkout / "pyproject.toml").is_file() and (checkout / "src/rapidkit/cli.py").is_file():
        files["pyproject.toml"] = dedent(files["pyproject.toml"]).lstrip()
        files["pyproject.toml"] += (
            "\n[tool.uv.sources]\nrapidkit = { path = "
            + json.dumps(checkout.as_posix())
            + ", editable = true }\n"
        )
        files["README.md"] = """
            # New RapidKit project

            The core package is linked to your local RapidKit checkout in pyproject.toml.

            ```bash
            uv sync
            cp .env.example .env
            uv run alembic revision --autogenerate -m initial
            uv run alembic upgrade head
            uv run uvicorn app.main:app --reload
            ```

            In another terminal:

            ```bash
            uv run rapidkit worker --registry app.tasks:registry
            ```

            Add models to app/models.py, then generate and review migrations.
            Enqueue using rapidkit.tasks.enqueue inside a database transaction.
            Update tool.uv.sources if you move the core checkout or publish a wheel.
        """
    files["README.md"] = dedent(files["README.md"]).lstrip() + dedent("""

        ## Optional authentication

        Add the JWT extra: `uv add "rapidkit-orm[auth]>=0.1,<0.2"`.
        Set RAPIDKIT_AUTH_ENABLED=true and RAPIDKIT_AUTH_SECRET_KEY in .env.
        Generate a secret with Python's `secrets.token_urlsafe(32)`.
        Do not use the example placeholder as a real secret.

        After enabling, business routes require Authorization: Bearer <token>.
        Health checks remain public. Swagger /docs has an Authorize button.
        Issue a local token with `uv run rapidkit token --subject demo-user`,
        then call GET /auth/me to check the identity.

        JWT-only mode has no built-in user registration or password login. In your
        own login flow, verify the user first, then call rapidkit.auth.create_access_token.
        Use rapidkit.auth.CurrentUser to inject identity into protected endpoints.

        ## Optional local users and RBAC

        Add local user dependencies: `uv add "rapidkit-orm[users]>=0.1,<0.2"`.
        Set RAPIDKIT_USERS_ENABLED=true (requires AUTH_ENABLED=true).
        Set RAPIDKIT_PERMISSIONS_ENABLED=true to additionally enable role permissions.
        Generate/review a migration if the user tables are not yet present, then upgrade head.
        Create the first administrator with `uv run rapidkit create-admin --username admin`.
        The command prompts for a password without echoing it. No default account is created.

        POST /auth/login accepts JSON username/password. Use its Bearer token for the API.
        /users and /roles management endpoints require a superuser.
        Use @rapidkit.permissions.permissions("module:action") below a route decorator,
        or Depends(require_permissions("module:action")), to restrict business endpoints.
        Unannotated business endpoints require login but no specific role permission.
        User disable/password changes revoke old tokens; role changes apply on the next request.

        ## Audit fields and record ownership

        Inherit rapidkit.BaseModel for integer id plus created_by/updated_by and UTC timestamps.
        Inherit rapidkit.OwnedModel to additionally include owner_id.
        Set RAPIDKIT_OWNERSHIP_ENABLED=true to restrict owned Repository operations to the user.
        Local users must be enabled. Superusers may access all owners.
        Record ownership cannot be reassigned through Repository writes.
        Run/review an autogenerated migration when adopting these bases in an existing project.
        get_session/get_transaction propagate the verified user into the Session.
        Outside HTTP, use Database.transaction(context=DataContext(...)) explicitly.
        Repository scoping is not database RLS.
        Raw SQL and direct Session queries need explicit scope.

        ## Optional browser console

        Set RAPIDKIT_ADMIN_ENABLED=true (requires local users and authentication).
        Visit /admin after creating an administrator. The console is disabled by default.
        Assets ship in the wheel; no Node installation or CDN is required to run it.
        Use rapidkit.admin.AdminModule and register_admin_module to add resource pages.
        User and role pages remain superuser-only. Business data uses the existing APIs.
        Browser tokens are kept in memory; refreshing the page requires signing in again.
    """)
    target.mkdir(parents=True, exist_ok=True)
    major, minor = (int(part) for part in __version__.split(".")[:2])
    upper = f"{major + 1}.0" if major else f"0.{minor + 1}"
    for relative, content in files.items():
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        content = content.replace(">=0.1,<0.2", f">={__version__},<{upper}")
        destination.write_text(dedent(content).lstrip(), encoding="utf-8")
    (target / "migrations/versions").mkdir(exist_ok=True)


async def run_worker(registry_path: str, once: bool):
    module, attribute = registry_path.split(":", 1)
    registry = getattr(importlib.import_module(module), attribute)
    settings = Settings()
    database = Database.from_settings(settings)
    try:
        worker = Worker(database, registry, settings)
        if once:
            handled = await worker.run_once()
            logging.info("Worker finished; handled=%s", handled)
        else:
            await worker.run()
    finally:
        await database.dispose()


async def create_admin(username: str, password: str):
    from rapidkit.users.schemas import UserCreate
    from rapidkit.users.service import create_user, ensure_users_available

    settings = Settings()
    if not settings.users_enabled:
        raise ValueError(
            "Enable RAPIDKIT_USERS_ENABLED and run migrations before creating an admin"
        )
    ensure_users_available()
    data = UserCreate(username=username, password=password)
    database = Database.from_settings(settings)
    try:
        async with database.transaction() as session:
            user = await create_user(session, data, superuser=True)
        return user.id
    finally:
        await database.dispose()


async def issue_local_token(subject: str):
    from rapidkit.auth import create_access_token

    settings = Settings()
    if not settings.users_enabled:
        return create_access_token(settings, subject)
    from rapidkit.users.models import User

    database = Database.from_settings(settings)
    try:
        async with database.session() as session:
            user = await session.get(User, subject)
            if user is None or not user.is_active:
                raise ValueError("Token subject must be the ID of an active local user")
            return create_access_token(settings, subject, claims={"ver": user.token_version})
    finally:
        await database.dispose()


def main():
    parser = argparse.ArgumentParser(description="RapidKit project and worker commands")
    parser.add_argument("--version", action="version", version=f"RapidKit {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("new", help="Generate a minimal project")
    new.add_argument("directory", type=Path)
    worker = commands.add_parser("worker", help="Run the persistent task worker")
    worker.add_argument("--registry", default="app.tasks:registry")
    worker.add_argument("--once", action="store_true")
    token = commands.add_parser("token", help="Issue a JWT locally using the configured secret")
    token.add_argument("--subject", required=True, help="Application user identifier")
    admin = commands.add_parser(
        "create-admin", help="Create an administrator with a hidden password prompt"
    )
    admin.add_argument("--username", required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command == "new":
        try:
            scaffold(args.directory)
        except ValueError as error:
            parser.error(str(error))
        print(f"Project created: {args.directory.resolve()}; see README.md for setup")
    elif args.command == "token":
        try:
            print(asyncio.run(issue_local_token(args.subject)))
        except (ValueError, RuntimeError) as error:
            parser.error(str(error))
    elif args.command == "create-admin":
        from getpass import getpass

        from sqlalchemy.exc import SQLAlchemyError

        from rapidkit.api import BusinessError

        password = getpass("Password (12-128 characters): ")
        if password != getpass("Confirm password: "):
            parser.error("Passwords do not match")
        try:
            print("Administrator created:", asyncio.run(create_admin(args.username, password)))
        except BusinessError as error:
            parser.error(error.message)
        except SQLAlchemyError:
            parser.error("Database operation failed; check the connection and run migrations first")
        except (ValueError, RuntimeError) as error:
            parser.error(str(error))
    else:
        # Console entry points do not automatically put the application cwd on sys.path.
        import sys

        sys.path.insert(0, str(Path.cwd()))
        try:
            asyncio.run(run_worker(args.registry, args.once))
        except KeyboardInterrupt:
            logging.info("Worker stopped")
