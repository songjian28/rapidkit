"""Copy to a generated project's app/main.py; see the Chinese integration guide."""

from datetime import datetime
from typing import Annotated

from fastapi import Depends, Query, Response
from pydantic import ConfigDict, model_validator
from sqlmodel import Field, SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from rapidkit import OwnedModel, Repository, create_app
from rapidkit.admin import AdminModule, register_admin_module
from rapidkit.api import BusinessError, Page, get_session, get_transaction
from rapidkit.permissions import permissions
from rapidkit.tasks import TaskRegistry, enqueue


class Note(OwnedModel, table=True):
    __tablename__ = "notes"
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(default="", max_length=10000)
    summary: str | None = Field(default=None, max_length=160)


class NoteCreate(SQLModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(default="", max_length=10000)


class NotePatch(SQLModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=120)
    body: str | None = Field(default=None, max_length=10000)

    @model_validator(mode="after")
    def nonempty_patch(self):
        if not self.model_fields_set or any(
            getattr(self, key) is None for key in self.model_fields_set
        ):
            raise ValueError("Supply at least one non-null field")
        return self


class NoteRead(SQLModel):
    id: int
    title: str
    body: str
    summary: str | None
    owner_id: str | None
    created_by: str | None
    updated_by: str | None
    created_at: datetime
    updated_at: datetime


registry = TaskRegistry()


@registry.task("notes.summary")
async def build_summary(context, payload):
    async with context.transaction() as session:
        repo = Repository(Note, session)
        note = await repo.get(payload["note_id"])
        if note is None:
            return {"skipped": True}
        # Compute from current data so retrying produces the same stored result.
        text = (note.body or note.title)[:160]
        await repo.update(note.id, {"summary": text})
        return {"note_id": note.id, "summary": text}


app = create_app()
ReadSession = Annotated[AsyncSession, Depends(get_session)]
WriteSession = Annotated[AsyncSession, Depends(get_transaction, scope="function")]


@app.post("/notes", response_model=NoteRead, status_code=201)
@permissions("notes:write")
async def create_note(data: NoteCreate, session: WriteSession):
    note = await Repository(Note, session).add(data.model_dump())
    await enqueue(session, "notes.summary", {"note_id": note.id})
    return note


@app.get("/notes", response_model=Page[NoteRead])
@permissions("notes:read")
async def list_notes(
    session: ReadSession,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    keyword: str | None = Query(None, max_length=120),
):
    filters = {"title": {"contains": keyword}} if keyword else None
    items, total = await Repository(Note, session).page(
        filters, offset=offset, limit=limit, order_by="-id"
    )
    return {"items": items, "total": total, "offset": offset, "limit": limit}


async def require_note(session, note_id):
    note = await Repository(Note, session).get(note_id)
    if note is None:
        raise BusinessError("Note not found", code="not_found", status_code=404)
    return note


@app.get("/notes/{note_id}", response_model=NoteRead)
@permissions("notes:read")
async def note_detail(note_id: int, session: ReadSession):
    return await require_note(session, note_id)


@app.get("/notes/{note_id}/summary")
@permissions("notes:read")
async def note_summary(note_id: int, session: ReadSession):
    note = await require_note(session, note_id)
    if note.summary is None:
        raise BusinessError("Summary pending", code="summary_pending", status_code=404)
    return {"note_id": note.id, "summary": note.summary}


@app.patch("/notes/{note_id}", response_model=NoteRead)
@permissions("notes:write")
async def edit_note(note_id: int, data: NotePatch, session: WriteSession):
    await require_note(session, note_id)
    repo = Repository(Note, session)
    await repo.update(note_id, {**data.model_dump(exclude_unset=True), "summary": None})
    await enqueue(session, "notes.summary", {"note_id": note_id})
    return await repo.get(note_id)


@app.delete("/notes/{note_id}", status_code=204)
@permissions("notes:write")
async def delete_note(note_id: int, session: WriteSession):
    if not await Repository(Note, session).delete(note_id):
        raise BusinessError("Note not found", code="not_found", status_code=404)
    return Response(status_code=204)


if app.state.settings.admin_enabled:
    register_admin_module(
        app,
        AdminModule(
            key="notes",
            title="笔记管理",
            item_label="笔记",
            description="创建笔记、管理自己的数据并生成后台摘要",
            icon="clipboard",
            endpoint="/notes",
            read_permission="notes:read",
            write_permission="notes:write",
            can_create=True,
            can_edit=True,
            can_delete=True,
            columns=[
                {"key": "id", "label": "编号", "format": "id"},
                {"key": "title", "label": "标题"},
                {"key": "summary", "label": "摘要"},
                {"key": "updated_at", "label": "更新时间", "format": "datetime"},
            ],
            fields=[
                {"key": "title", "label": "标题", "min_length": 1, "max_length": 120},
                {
                    "key": "body",
                    "label": "正文",
                    "kind": "textarea",
                    "required": False,
                    "max_length": 10000,
                },
            ],
            detail_actions=[
                {
                    "label": "查看摘要",
                    "path": "/notes/{id}/summary",
                    "permission": "notes:read",
                    "not_found_message": "摘要尚未生成，请稍后重试。",
                }
            ],
        ),
    )
