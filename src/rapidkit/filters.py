"""Compile nested dictionary conditions to bound SQLAlchemy expressions."""

import operator
from collections.abc import Callable, Mapping
from typing import Any

from sqlalchemy import and_, inspect, or_, true
from sqlalchemy.sql.elements import ColumnElement

Filter = Mapping[str, Any]
FilterOperator = Callable[[Any, Any], ColumnElement[bool]]


def _membership(column, value, *, negate=False):
    if not isinstance(value, (list, tuple, set, frozenset)):
        raise ValueError("in/not_in requires a list, tuple or set")
    return column.not_in(value) if negate else column.in_(value)


def _text(column, value, method, *, literal=False):
    if not isinstance(value, str):
        raise ValueError(f"{method} requires a string")
    kwargs = {"autoescape": True} if literal else {}
    return getattr(column, method)(value, **kwargs)


def _between(column, value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError("between requires [lower, upper]")
    return column.between(*value)


def _is_null(column, value):
    if not isinstance(value, bool):
        raise ValueError("is_null requires a boolean")
    return column.is_(None) if value else column.is_not(None)


OPERATORS: dict[str, FilterOperator] = {
    "eq": operator.eq,
    "=": operator.eq,
    "==": operator.eq,
    "ne": operator.ne,
    "!=": operator.ne,
    "<>": operator.ne,
    "gt": operator.gt,
    ">": operator.gt,
    "gte": operator.ge,
    "ge": operator.ge,
    ">=": operator.ge,
    "lt": operator.lt,
    "<": operator.lt,
    "lte": operator.le,
    "le": operator.le,
    "<=": operator.le,
    "in": _membership,
    "not_in": lambda column, value: _membership(column, value, negate=True),
    "like": lambda column, value: _text(column, value, "like"),
    "not_like": lambda column, value: _text(column, value, "not_like"),
    "ilike": lambda column, value: _text(column, value, "ilike"),
    "not_ilike": lambda column, value: _text(column, value, "not_ilike"),
    "contains": lambda column, value: _text(column, value, "contains", literal=True),
    "icontains": lambda column, value: _text(column, value, "icontains", literal=True),
    "startswith": lambda column, value: _text(column, value, "startswith", literal=True),
    "endswith": lambda column, value: _text(column, value, "endswith", literal=True),
    "between": _between,
    "is_null": _is_null,
}


class FilterBuilder:
    def __init__(self, model, operators: Mapping[str, FilterOperator] | None = None):
        self.model = model
        self.fields = {attribute.key for attribute in inspect(model).column_attrs}
        self.operators = dict(OPERATORS)
        for name, handler in (operators or {}).items():
            if not isinstance(name, str) or not name.strip() or not callable(handler):
                raise ValueError("Custom operators require a nonempty name and callable handler")
            self.operators[name.strip().lower()] = handler

    def column(self, name: str):
        if not isinstance(name, str) or name not in self.fields:
            raise ValueError(f"Unknown column: {name!r}")
        return getattr(self.model, name)

    def build(self, filters: Filter | None) -> ColumnElement[bool]:
        if filters is None:
            return true()
        if not isinstance(filters, Mapping):
            raise ValueError("Filters must be a dictionary")
        return self._group(filters, join="and", depth=0, root=True)

    def _group(self, node, *, join, depth, root=False):
        if depth > 32:
            raise ValueError("Filter nesting exceeds 32 levels")
        parts = []
        if isinstance(node, Mapping):
            for key, value in node.items():
                if isinstance(key, str) and key.lower() in {"and", "or"}:
                    parts.append(self._group(value, join=key.lower(), depth=depth + 1))
                else:
                    parts.append(self._field(key, value))
        elif isinstance(node, (list, tuple)):
            for child in node:
                if not isinstance(child, Mapping):
                    raise ValueError("Each and/or group item must be a dictionary")
                parts.append(self._group(child, join="and", depth=depth + 1))
        else:
            raise ValueError("and/or requires a dictionary or list of dictionaries")
        if not parts:
            if root:
                return true()
            raise ValueError("Nested and/or groups cannot be empty")
        return or_(*parts) if join == "or" else and_(*parts)

    def _field(self, name, value):
        column = self.column(name)
        if not isinstance(value, Mapping):
            return column == value
        if not value:
            raise ValueError("A field's operator dictionary cannot be empty")
        if "op" in value or "value" in value:
            if "value" not in value or value.keys() - {"op", "value"}:
                raise ValueError(
                    "An explicit condition accepts only op and value; value is required"
                )
            return self._apply(column, value.get("op", "eq"), value["value"])
        return and_(*(self._apply(column, op, operand) for op, operand in value.items()))

    def _apply(self, column, op, value):
        if not isinstance(op, str) or op.strip().lower() not in self.operators:
            raise ValueError(f"Unknown filter operator: {op!r}")
        result = self.operators[op.strip().lower()](column, value)
        if not isinstance(result, ColumnElement):
            raise ValueError("Custom operators must return a SQLAlchemy boolean expression")
        return result
