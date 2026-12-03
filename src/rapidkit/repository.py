"""Transaction-neutral CRUD with dictionary writes and nested conditions."""

from collections.abc import Mapping, Sequence
from typing import Any, Generic, Literal, TypeVar

from pydantic import TypeAdapter
from sqlalchemy import delete, func, inspect, update
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from rapidkit.filters import Filter, FilterBuilder, FilterOperator
from rapidkit.models import AuditFields, OwnershipFields
from rapidkit.ownership import AUDIT_FIELDS, audit_values, scoped_condition

Model = TypeVar("Model", bound=SQLModel)


class Repository(Generic[Model]):
    """Only flush, never commit. Callers own business transaction boundaries."""

    def __init__(
        self,
        model: type[Model],
        session: AsyncSession,
        *,
        operators: Mapping[str, FilterOperator] | None = None,
    ):
        self.model = model
        self.session = session
        self.filters = FilterBuilder(model, operators)
        self.primary_keys = [
            attribute.key
            for attribute in inspect(model).column_attrs
            if any(column.primary_key for column in attribute.columns)
        ]

    def _order(self, order_by):
        if order_by is None:
            return [self.filters.column(key).asc() for key in self.primary_keys]
        if isinstance(order_by, str):
            order_by = [order_by]
        if not isinstance(order_by, (list, tuple)) or not order_by:
            raise ValueError("order_by requires a field name or nonempty list of field names")
        columns = []
        names = set()
        for name in order_by:
            if not isinstance(name, str) or not name:
                raise ValueError("Sort fields must be nonempty strings")
            descending = name.startswith("-")
            key = name[1:] if descending else name
            column = self.filters.column(key)
            names.add(key)
            columns.append(column.desc() if descending else column.asc())
        # Stable ordering even when the selected sort field has duplicate values.
        columns.extend(
            self.filters.column(key).asc() for key in self.primary_keys if key not in names
        )
        return columns

    @staticmethod
    def _pagination(offset, limit):
        if offset < 0 or not 1 <= limit <= 100:
            raise ValueError("offset >= 0 and 1 <= limit <= 100 required")

    async def get(self, key: Any) -> Model | None:
        if isinstance(key, Mapping):
            return await self.find_one(key)
        if issubclass(self.model, OwnershipFields):
            values = key if isinstance(key, tuple) else (key,)
            if len(values) != len(self.primary_keys):
                raise ValueError("Supply every primary key value")
            return await self.find_one(dict(zip(self.primary_keys, values, strict=True)))
        return await self.session.get(self.model, key)

    async def find(
        self,
        filters: Filter | None = None,
        *,
        offset: int = 0,
        limit: int = 100,
        order_by: str | list[str] | None = None,
    ) -> list[Model]:
        self._pagination(offset, limit)
        rows = await self.session.exec(
            select(self.model)
            .where(scoped_condition(self.model, self.session, self.filters.build(filters)))
            .order_by(*self._order(order_by))
            .offset(offset)
            .limit(limit)
        )
        return list(rows.all())

    async def find_one(self, filters: Filter | None = None) -> Model | None:
        rows = await self.find(filters, limit=1)
        return rows[0] if rows else None

    async def count(self, filters: Filter | None = None) -> int:
        return (
            await self.session.exec(
                select(func.count())
                .select_from(self.model)
                .where(scoped_condition(self.model, self.session, self.filters.build(filters)))
            )
        ).one()

    async def exists(self, filters: Filter | None = None) -> bool:
        return await self.find_one(filters) is not None

    async def page(
        self,
        filters: Filter | None = None,
        *,
        offset: int = 0,
        limit: int = 20,
        order_by: str | list[str] | None = None,
    ) -> tuple[list[Model], int]:
        self._pagination(offset, limit)
        # Compile both conditions and ordering before executing either query.
        self.filters.build(filters)
        self._order(order_by)
        total = await self.count(filters)
        rows = await self.find(filters, offset=offset, limit=limit, order_by=order_by)
        return rows, total

    def _write_fields(self, data, *, updating=False):
        if not isinstance(data, Mapping) or (updating and not data):
            raise ValueError("Write data must be a dictionary; update data cannot be empty")
        for name in data:
            self.filters.column(name)
            if (issubclass(self.model, AuditFields) and name in AUDIT_FIELDS) or (
                issubclass(self.model, OwnershipFields) and name == "owner_id"
            ):
                raise ValueError("Audit and ownership fields are managed by the server")
            if updating and name in self.primary_keys:
                raise ValueError("Updating primary keys is not supported")
        return dict(data)

    def _entity(self, entity: Model | Mapping[str, Any]) -> Model:
        if isinstance(entity, Mapping):
            return self.model.model_validate(self._write_fields(entity))
        if not isinstance(entity, self.model):
            raise ValueError(f"Expected a {self.model.__name__} instance or dictionary")
        return entity

    async def add(self, entity: Model | Mapping[str, Any]) -> Model:
        entity = self._entity(entity)
        self.session.add(entity)
        await self.session.flush()
        return entity

    @staticmethod
    def _batch(items):
        if not isinstance(items, Sequence) or isinstance(items, (str, bytes, bytearray)):
            raise ValueError("Batch items must be a list or tuple")
        return items

    async def add_many(self, items: Sequence[Model | Mapping[str, Any]]) -> list[Model]:
        """Validate the whole input, add all entities, then flush once without committing."""
        entities = [self._entity(item) for item in self._batch(items)]
        if not entities:
            return []
        self.session.add_all(entities)
        await self.session.flush()
        return entities

    def _target(self, target, *, allow_all):
        if target is None or isinstance(target, Mapping):
            if not target and not allow_all:
                raise ValueError("Empty update/delete filters require allow_all=True")
            return self.filters.build(target)
        if len(self.primary_keys) != 1:
            raise ValueError("Use a filter dictionary for models with composite primary keys")
        return self.filters.column(self.primary_keys[0]) == target

    def _update_statement(self, target, data, *, allow_all=False):
        values = self._write_fields(data, updating=True)
        # Partial updates validate individual fields; cross-field business rules belong
        # in the caller's input schema/service, before opening a write transaction.
        values = {
            name: TypeAdapter(self.model.model_fields[name].rebuild_annotation()).validate_python(
                value
            )
            for name, value in values.items()
        }
        condition = scoped_condition(
            self.model, self.session, self._target(target, allow_all=allow_all)
        )
        return (
            update(self.model)
            .where(condition)
            .values(**values, **audit_values(self.model, self.session))
            .execution_options(synchronize_session="fetch")
        )

    async def update(
        self,
        target: Any,
        data: Mapping[str, Any],
        *,
        allow_all: bool = False,
    ) -> int:
        result = await self.session.exec(self._update_statement(target, data, allow_all=allow_all))
        await self.session.flush()
        return result.rowcount

    async def update_many(
        self,
        items: Sequence[Mapping[str, Any]],
        *,
        by: Literal["primary_key", "filters"] = "primary_key",
        allow_all: bool = False,
    ) -> int:
        """Apply per-row values or per-item conditions, in input order, without committing.

        Validate every item before the first SQL statement. SQL errors must propagate
        through the caller's transaction context so the whole transaction rolls back.
        """
        if by not in {"primary_key", "filters"}:
            raise ValueError("by must be 'primary_key' or 'filters'")
        statements = []
        for item in self._batch(items):
            if not isinstance(item, Mapping):
                raise ValueError("Each update item must be a dictionary")
            if by == "filters":
                if item.keys() != {"where", "data"}:
                    raise ValueError("Filter update items require exactly where and data")
                target, data = item["where"], item["data"]
                if target is not None and not isinstance(target, Mapping):
                    raise ValueError("where must be a filter dictionary or None")
            else:
                if any(key not in item or item[key] is None for key in self.primary_keys):
                    raise ValueError(
                        "Each update item requires every primary key with a non-null value"
                    )
                target = {
                    key: TypeAdapter(
                        self.model.model_fields[key].rebuild_annotation()
                    ).validate_python(item[key])
                    for key in self.primary_keys
                }
                data = {key: value for key, value in item.items() if key not in self.primary_keys}
            statements.append(self._update_statement(target, data, allow_all=allow_all))
        if not statements:
            return 0
        affected = 0
        for statement in statements:
            result = await self.session.exec(statement)
            affected += result.rowcount
        await self.session.flush()
        return affected

    async def delete(self, target: Any, *, allow_all: bool = False) -> int | None:
        if isinstance(target, self.model):
            if isinstance(target, OwnershipFields):
                # Enforce ownership in the DELETE itself, even for detached or preloaded objects.
                keys = {name: getattr(target, name) for name in self.primary_keys}
                await self.delete(keys)
                return None
            # Backward-compatible ORM delete path, including mapper-level behavior.
            await self.session.delete(target)
            await self.session.flush()
            return None
        condition = scoped_condition(
            self.model, self.session, self._target(target, allow_all=allow_all)
        )
        result = await self.session.exec(
            delete(self.model).where(condition).execution_options(synchronize_session="fetch")
        )
        await self.session.flush()
        return result.rowcount
