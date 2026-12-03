"""Example business modules, independently registered with the optional console."""

from rapidkit.admin import AdminModule, register_admin_module


def register_modules(app):
    if not app.state.settings.admin_enabled:
        return
    register_admin_module(
        app,
        AdminModule(
            key="products",
            title="商品管理",
            item_label="商品",
            description="维护共享商品目录与可售库存",
            icon="box",
            endpoint="/products",
            read_permission="products:read",
            write_permission="products:write",
            edit_method="PUT",
            can_create=True,
            can_edit=True,
            can_delete=True,
            columns=[
                {"key": "id", "label": "编号", "format": "id"},
                {"key": "name", "label": "商品名称"},
                {"key": "price_cents", "label": "单价", "format": "money"},
                {"key": "stock", "label": "库存"},
                {"key": "updated_at", "label": "最近更新", "format": "datetime"},
            ],
            fields=[
                {"key": "name", "label": "商品名称", "max_length": 120},
                {"key": "price_cents", "label": "价格（分）", "kind": "number", "minimum": 0},
                {"key": "stock", "label": "库存", "kind": "number", "minimum": 0},
            ],
        ),
    )
    register_admin_module(
        app,
        AdminModule(
            key="orders",
            title="订单管理",
            description="查看订单、处理回执与数据归属",
            icon="clipboard",
            item_label="订单",
            endpoint="/orders",
            read_permission="orders:read",
            write_permission="orders:write",
            can_create=True,
            detail_actions=[
                {
                    "label": "查看回执",
                    "path": "/orders/{id}/receipt",
                    "permission": "orders:read",
                    "not_found_message": "回执尚未生成或当前账号不可访问，请稍后重试。",
                }
            ],
            columns=[
                {"key": "id", "label": "订单编号", "format": "id"},
                {"key": "product_id", "label": "商品编号"},
                {"key": "quantity", "label": "数量"},
                {"key": "total_cents", "label": "订单金额", "format": "money"},
                {"key": "owner_id", "label": "数据归属", "format": "id"},
                {"key": "created_at", "label": "创建时间", "format": "datetime"},
            ],
            fields=[
                {"key": "product_id", "label": "商品编号", "kind": "number", "minimum": 1},
                {
                    "key": "quantity",
                    "label": "购买数量",
                    "kind": "number",
                    "minimum": 1,
                    "maximum": 10000,
                },
            ],
        ),
    )
    register_admin_module(
        app,
        AdminModule(
            key="tasks",
            title="后台任务",
            item_label="任务",
            description="跟踪任务进度、执行次数和处理结果",
            icon="tasks",
            kind="tasks",
            endpoint="/tasks",
            read_permission="tasks:read",
            columns=[
                {"key": "id", "label": "任务编号", "format": "id"},
                {"key": "name", "label": "任务名称"},
                {"key": "status", "label": "状态", "format": "status"},
                {"key": "attempts", "label": "执行次数"},
                {"key": "created_at", "label": "创建时间", "format": "datetime"},
            ],
        ),
    )
