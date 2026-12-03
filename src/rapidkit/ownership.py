"""Explicit, session-local identity; repository row scope and ORM audit hooks."""

from dataclasses import dataclass

from sqlalchemy import and_, event, inspect, true
from sqlmodel import Session

from rapidkit.models import AuditFields, OwnershipFields, utc_now

CONTEXT_KEY = "rapidkit_data_context"
AUDIT_FIELDS = frozenset({"created_by", "updated_by", "created_at", "updated_at"})


class DataAccessError(PermissionError):
    pass


@dataclass(frozen=True)
class DataContext:
    actor_id: str | None = None
    ownership_enabled: bool = False
    is_admin: bool = False
    is_system: bool = False
    owner_id: str | None = None

    def __post_init__(self):
        if self.actor_id is not None and (not self.actor_id.strip() or len(self.actor_id) > 128):
            raise ValueError("actor_id must be a nonempty string of at most 128 characters")
        if (self.is_admin or self.is_system) and self.actor_id is None:
            raise ValueError("Privileged contexts require an explicit audit actor")
        if self.owner_id is not None and (
            not self.is_system or not self.owner_id.strip() or len(self.owner_id) > 128
        ):
            raise ValueError("Only trusted system contexts can specify a delegated owner")

    @property
    def owner(self):
        return self.owner_id if self.owner_id is not None else self.actor_id

    @classmethod
    def system(cls, *, owner_id: str | None = None):
        return cls(actor_id="system", ownership_enabled=True, is_system=True, owner_id=owner_id)


def get_data_context(session) -> DataContext:
    return session.info.get(CONTEXT_KEY, DataContext())


def scope_condition(model, session):
    context = get_data_context(session)
    if not issubclass(model, OwnershipFields) or not context.ownership_enabled:
        return true()
    if context.actor_id is None:
        raise DataAccessError("An authenticated data context is required for owned records")
    if context.is_admin or context.is_system:
        return true()
    return model.owner_id == context.owner


def scoped_condition(model, session, condition):
    return and_(scope_condition(model, session), condition)


def audit_values(model, session):
    if issubclass(model, AuditFields):
        return {"updated_by": get_data_context(session).actor_id, "updated_at": utc_now()}
    return {}


class ManagedSession(Session):
    """Only RapidKit's own sessions receive audit and ORM write guards."""


def _check_object(context, entity):
    if isinstance(entity, OwnershipFields) and context.ownership_enabled:
        if context.actor_id is None:
            raise DataAccessError("Owned records require an authenticated data context")
        if not (context.is_admin or context.is_system) and entity.owner_id != context.owner:
            raise DataAccessError("The record belongs to another user")


@event.listens_for(ManagedSession, "before_flush")
def stamp_and_guard(session, flush_context, instances):
    context = get_data_context(session)
    now = utc_now()
    for entity in session.new:
        if isinstance(entity, OwnershipFields):
            if context.ownership_enabled and context.actor_id is None:
                raise DataAccessError(
                    "Creating owned records requires an authenticated data context"
                )
            entity.owner_id = context.owner
        if isinstance(entity, AuditFields):
            entity.created_by = entity.updated_by = context.actor_id
            entity.created_at = entity.updated_at = now
    for entity in session.dirty:
        if entity in session.new:
            continue
        state = inspect(entity)
        if isinstance(entity, OwnershipFields) and state.attrs.owner_id.history.has_changes():
            raise DataAccessError("Changing record ownership is not supported")
        _check_object(context, entity)
        if isinstance(entity, AuditFields):
            immutable = [
                "created_by",
                "created_at",
                *[column.key for column in state.mapper.primary_key],
            ]
            if any(state.attrs[name].history.has_changes() for name in immutable):
                raise DataAccessError("Primary keys and creation audit fields are immutable")
            if session.is_modified(entity, include_collections=False):
                entity.updated_by, entity.updated_at = context.actor_id, now
    for entity in session.deleted:
        _check_object(context, entity)
