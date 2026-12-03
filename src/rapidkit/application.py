import logging
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import Depends, FastAPI, Request, routing
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy import text

from rapidkit.api import BusinessError
from rapidkit.auth import (
    AuthUser,
    CurrentUser,
    authenticate_request,
    ensure_auth_available,
    public_endpoint,
)
from rapidkit.config import Settings
from rapidkit.db import Database
from rapidkit.ownership import DataAccessError

logger = logging.getLogger("rapidkit.http")


def create_app(settings: Settings | None = None, *, database: Database | None = None) -> FastAPI:
    settings = settings or Settings()
    if settings.auth_enabled:
        ensure_auth_available(settings)
    if settings.users_enabled:
        from rapidkit.users.service import ensure_users_available

        ensure_users_available()
    database = database or Database.from_settings(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        try:
            yield
        finally:
            await database.dispose()

    dependencies = [Depends(authenticate_request)] if settings.auth_enabled else []
    app = FastAPI(title=settings.app_name, lifespan=lifespan, dependencies=dependencies)
    app.state.settings = settings
    app.state.database = database
    default_openapi = app.openapi

    def openapi():
        schema = default_openapi()
        # Newer FastAPI versions keep included routers nested; older ones flatten them.
        routes = getattr(routing, "iter_route_contexts", lambda routes: routes)(app.routes)
        for route in routes:
            if isinstance(getattr(route, "original_route", route), APIRoute) and getattr(
                route.endpoint, "__rapidkit_public__", False
            ):
                for method in route.methods:
                    operation = (
                        schema.get("paths", {}).get(route.path_format, {}).get(method.lower())
                    )
                    if operation is not None:
                        operation["security"] = []
        return schema

    app.openapi = openapi

    @app.exception_handler(BusinessError)
    async def business_error_handler(request: Request, error: BusinessError):
        return JSONResponse(
            status_code=error.status_code,
            content={"error": {"code": error.code, "message": error.message}},
        )

    @app.exception_handler(DataAccessError)
    async def data_access_error(request: Request, error: DataAccessError):
        return JSONResponse(status_code=403, content={"detail": "Data access denied"})

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        request_id = uuid4().hex
        request.state.request_id = request_id
        start = time.monotonic()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        logger.info(
            "%s %s status=%s ms=%.1f request_id=%s",
            request.method,
            request.url.path,
            response.status_code,
            (time.monotonic() - start) * 1000,
            request_id,
        )
        return response

    @app.get("/health/live", tags=["health"], openapi_extra={"security": []})
    @public_endpoint
    async def live():
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"], openapi_extra={"security": []})
    @public_endpoint
    async def ready():
        try:
            async with database.session() as session:
                await session.exec(text("SELECT 1"))
        except Exception:
            logger.exception("Database readiness check failed")
            return JSONResponse(status_code=503, content={"status": "unavailable"})
        return {"status": "ok"}

    if settings.auth_enabled:

        @app.get("/auth/me", response_model=AuthUser, tags=["auth"])
        async def me(user: CurrentUser):
            return user

    if settings.users_enabled:
        from rapidkit.users.routes import account_router, roles_router, users_router

        @app.exception_handler(RequestValidationError)
        async def invalid_input(request: Request, error: RequestValidationError):
            # Do not echo passwords or other request body values in validation responses.
            errors = [{key: item[key] for key in ("type", "loc", "msg")} for item in error.errors()]
            return JSONResponse(status_code=422, content={"detail": errors})

        app.include_router(account_router)
        app.include_router(users_router)
        if settings.permissions_enabled:
            app.include_router(roles_router)
    if settings.admin_enabled:
        from rapidkit.admin.routes import setup_admin

        setup_admin(app)
    return app
