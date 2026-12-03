"""Optional modular browser console; all data operations use existing protected APIs."""

from rapidkit.admin.registry import (
    AdminColumn,
    AdminDetailAction,
    AdminField,
    AdminModule,
    register_admin_module,
)

__all__ = ["AdminColumn", "AdminDetailAction", "AdminField", "AdminModule", "register_admin_module"]
