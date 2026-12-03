from html import escape
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from rapidkit.admin.registry import AdminModule, register_admin_module, visible_modules
from rapidkit.auth import CurrentUser, public_endpoint

STATIC = Path(__file__).parent / "static"


def setup_admin(app):
    app.state.admin_modules = {}
    register_admin_module(
        app,
        AdminModule(
            key="users",
            title="用户管理",
            description="管理成员账号、状态与角色分配",
            icon="users",
            kind="users",
            endpoint="/users",
            admin_only=True,
            can_create=True,
            can_edit=True,
            can_delete=True,
            columns=[
                {"key": "username", "label": "用户"},
                {"key": "display_name", "label": "显示名称"},
                {"key": "is_active", "label": "账号状态", "format": "boolean"},
                {"key": "is_superuser", "label": "管理员", "format": "boolean"},
                {"key": "created_at", "label": "创建时间", "format": "datetime"},
            ],
            fields=[
                {
                    "key": "username",
                    "label": "用户名",
                    "create_only": True,
                    "min_length": 3,
                    "max_length": 64,
                },
                {"key": "display_name", "label": "显示名称", "required": False, "max_length": 120},
                {
                    "key": "password",
                    "label": "密码",
                    "kind": "password",
                    "min_length": 12,
                    "max_length": 128,
                    "help": "12–128 个字符；编辑时留空则保持原密码",
                },
                {"key": "is_active", "label": "启用账号", "kind": "boolean", "edit_only": True},
            ],
        ),
    )
    if app.state.settings.permissions_enabled:
        register_admin_module(
            app,
            AdminModule(
                key="roles",
                title="角色管理",
                description="通过角色组合接口权限，变更即时生效",
                icon="shield",
                kind="roles",
                endpoint="/roles",
                admin_only=True,
                can_create=True,
                can_edit=True,
                can_delete=True,
                columns=[
                    {"key": "name", "label": "角色名称"},
                    {"key": "description", "label": "说明"},
                    {"key": "permissions", "label": "权限范围"},
                ],
                fields=[
                    {
                        "key": "name",
                        "label": "角色名称",
                        "create_only": True,
                        "max_length": 64,
                        "help": "小写字母、数字、下划线或短横线",
                    },
                    {
                        "key": "description",
                        "label": "角色说明",
                        "required": False,
                        "max_length": 255,
                    },
                    {
                        "key": "permissions",
                        "label": "访问权限",
                        "kind": "permissions",
                        "required": False,
                    },
                ],
            ),
        )
        register_admin_module(
            app,
            AdminModule(
                key="permissions",
                title="权限目录",
                description="查看已注册模块的权限代码",
                icon="key",
                kind="permissions",
                endpoint="/permissions",
                admin_only=True,
            ),
        )
    router = APIRouter(include_in_schema=False)

    @router.get("/admin", response_class=HTMLResponse)
    @router.get("/admin/", response_class=HTMLResponse)
    @public_endpoint
    async def admin_page(request: Request):
        root = escape(request.scope.get("root_path", "").rstrip("/"), quote=True)
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        html = html.replace("__API_ROOT__", root).replace(
            "__APP_NAME__", escape(app.state.settings.app_name)
        )
        return HTMLResponse(
            html,
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "same-origin",
                "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; "
                "img-src 'self' data:; connect-src 'self'; base-uri 'none'; object-src 'none'; "
                "frame-ancestors 'none'; form-action 'self'",
            },
        )

    @router.get("/admin/api/modules")
    async def module_manifest(request: Request, user: CurrentUser):
        settings = request.app.state.settings
        return {
            "app_name": settings.app_name,
            "modules": visible_modules(app, user),
            "features": {
                "permissions": settings.permissions_enabled,
                "ownership": settings.ownership_enabled,
            },
            "user": {
                "id": user.user_id,
                "is_superuser": user.is_superuser,
                "permissions": sorted(user.permissions),
            },
        }

    app.include_router(router)
    app.mount("/admin/assets", StaticFiles(directory=STATIC), name="rapidkit-admin-assets")
