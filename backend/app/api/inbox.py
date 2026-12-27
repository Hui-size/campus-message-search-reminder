"""v2 消息与待办路由，JSON 请求按统一契约校验。"""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import AwareDatetime

from app.api.media import preview
from app.api.chat_preview import preview_chat
from app.api.source_actions import register_source_actions
from app.api.chat_import import ChatImport, chat_form
from app.api.routes import auth, body, listing, ok, run_index
from app.db.memory import require

router = APIRouter(prefix="/api")


@router.post("/message-sources", status_code=201)
async def create_source(data=body("MessageSourceInput"), w=auth):
    return ok(
        w.inbox.create(
            data["kb_id"],
            data["name"].strip(),
            data["kind"],
            data.get("timezone", "Asia/Shanghai"),
        )
    )


@router.get("/message-sources")
async def sources(kb_id: UUID, w=auth):
    groups = listing(w, kb_id, w.inbox.sources)
    batches = {group["source_id"]: [] for group in groups}
    for doc_id, (source_id, _) in w.inbox.batches.items():
        if source_id in batches:
            batches[source_id].append(doc_id)
    return ok([dict(group, doc_ids=batches[group["source_id"]]) for group in groups])


register_source_actions(router, auth, body, ok, persistent=False)
router.add_api_route("/media-preview", preview, methods=["POST"], dependencies=[auth])

@router.post("/chat-preview")
async def chat_preview(request: Request, w=auth):
    return await preview_chat(request, w, ok)

@router.post("/chat-imports", status_code=202)
async def upload(w=auth, form: ChatImport = Depends(chat_form)):
    kb_id, source_id = str(form.kb_id), str(form.source_id)
    w.inbox.source(kb_id, source_id)
    doc = w.inbox.import_text(kb_id, source_id, await form.content(), pending=True)
    await run_index(w, doc["doc_id"])
    return ok(doc)


@router.get("/chat-messages")
async def messages(
    kb_id: UUID,
    source_id: UUID,
    sender: str | None = Query(None, min_length=1, max_length=255),
    start_at: AwareDatetime | None = None,
    end_at: AwareDatetime | None = None,
    w=auth,
):
    filters = {"source_id": str(source_id)}
    if sender is not None:
        filters["sender"] = sender
    if start_at:
        filters["start_at"] = start_at.isoformat()
    if end_at:
        filters["end_at"] = end_at.isoformat()
    return ok(w.inbox.select(w.repo.scope(str(kb_id)), filters))


@router.get("/chat-messages/{msg_id}/context")
async def context(
    msg_id: UUID,
    kb_id: UUID,
    source_id: UUID,
    radius: int = Query(2, ge=0, le=10),
    w=auth,
):
    rows = w.inbox.select(w.repo.scope(str(kb_id)), {"source_id": str(source_id)})
    pos = next((i for i, m in enumerate(rows) if m["msg_id"] == str(msg_id)), None)
    require(pos is not None)
    return ok(
        {
            "focus_id": str(msg_id),
            "messages": rows[max(0, pos - radius) : pos + radius + 1],
        }
    )


@router.post("/task-suggestions")
async def suggestions(data=body("SuggestionInput"), w=auth):
    rows = w.inbox.evidence(data["kb_id"], data["msg_ids"], data["source_id"])
    return ok(
        w.agent.suggest_tasks([dict(r, sent_at=r["sent_at"].isoformat()) for r in rows])
    )


def timestamps(values):
    result = dict(values)
    for key in ("due_at", "remind_at"):
        if key in result:
            result[key] = datetime.fromisoformat(result[key])
    return result


def clock():
    return datetime.now(UTC)


@router.post("/reminders", status_code=201)
async def confirm(response: Response, data=body("ReminderInput"), w=auth):
    values = timestamps({"assignee": "", "location": "", **data})
    item, created = w.reminders.create(values, clock())
    if not created:
        response.status_code = 200
    return ok(item)


@router.get("/reminders")
async def reminders(
    kb_id: UUID,
    view: Literal["due"] | None = None,
    status: Literal["pending", "completed", "cancelled"] | None = None,
    start_at: AwareDatetime | None = None,
    end_at: AwareDatetime | None = None,
    w=auth,
):
    require(
        not start_at or not end_at or start_at < end_at,
        "VALIDATION_ERROR",
        "时间范围无效",
    )
    current = clock()
    rows = [
        w.reminders.present(item, current)
        for item in listing(w, kb_id, w.reminders.items)
    ]
    return ok(
        sorted(
            [
                r
                for r in rows
                if (not view or r["is_due"])
                and (not status or status == r["status"])
                and (not start_at or start_at <= r["due_at"])
                and (not end_at or r["due_at"] < end_at)
            ],
            key=lambda r: r["due_at"],
        )
    )


@router.post("/reminders/delete-completed")
async def delete_completed(data=body("DeleteCompleted"), w=auth):
    return ok(w.reminders.delete_completed(data["kb_id"], data["reminder_ids"]))


@router.patch("/reminders/{reminder_id}")
async def update(reminder_id: UUID, data=body("ReminderPatch"), w=auth):
    return ok(w.reminders.update(str(reminder_id), timestamps(data), clock()))
