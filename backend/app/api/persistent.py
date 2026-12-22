"""HTTP contract backed by SQLAlchemy transactions and durable storage."""

import asyncio
from datetime import UTC, datetime
import json
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Form,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import StreamingResponse
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import AwareDatetime

from app.contracts import ContractError
from app.core.config import SPEC, uid
from app.core.security import issue_token, read_token
from app.db.database import Database
from app.rag.qa import RagService, local_evidence
from app.services.persistent import (
    ATTACHMENT_LIMIT,
    PersistentWorkspace,
    authenticate,
    create_account,
    load_user,
    require,
)


def ok(data):
    return dict(code="OK", message="成功", request_id=uid(), data=data)


def event(name, data):
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def create_router(
    db: Database, settings, busy: set[str], rag_factory=RagService
) -> APIRouter:
    router = APIRouter(prefix="/api")

    def body(name):
        validator = Draft202012Validator(
            {
                "components": SPEC["components"],
                "allOf": [SPEC["components"]["schemas"][name]],
            },
            format_checker=FormatChecker(),
        )

        def parse(payload: dict):
            require(
                validator.is_valid(payload)
                and all(
                    not isinstance(value, str)
                    or value.strip()
                    or key in {"assignee", "location"}
                    for key, value in payload.items()
                ),
                "VALIDATION_ERROR",
                "请检查输入字段和长度",
            )
            return payload

        return Depends(parse)

    def auth(request: Request):
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        user_id = read_token(token, settings.session_secret)
        user = load_user(db, user_id) if scheme.lower() == "bearer" and user_id else None
        require(user, "UNAUTHORIZED", "请重新登录")
        return PersistentWorkspace(
            db, user, busy=busy, rag_factory=rag_factory
        )

    credentials = body("Credentials")
    protected = Depends(auth)

    @router.post("/auth/register", status_code=201)
    async def register(data=credentials):
        username = data["username"].strip()
        return ok(
            await asyncio.to_thread(create_account, db, username, data["password"])
        )

    @router.post("/auth/login")
    async def login(data=credentials):
        user = await asyncio.to_thread(
            authenticate, db, data["username"].strip(), data["password"]
        )
        token = issue_token(user["user_id"], settings.session_secret, settings.token_ttl_seconds)
        return ok(
            dict(
                access_token=token,
                token_type="Bearer",
                expires_in=settings.token_ttl_seconds,
                user=user,
            )
        )

    @router.get("/auth/me")
    async def me(w=protected):
        return ok(w.user)

    @router.get("/kbs")
    async def kbs(w=protected):
        return ok(w.list_kbs())

    @router.post("/kbs", status_code=201)
    async def create_kb(data=body("KBInput"), w=protected):
        return ok(w.create_kb(data))

    @router.get("/kbs/{kb_id}")
    async def kb(kb_id: UUID, w=protected):
        return ok(w.get_kb(str(kb_id)))

    @router.delete("/kbs/{kb_id}")
    async def delete_kb(kb_id: UUID, w=protected):
        return ok(w.delete_kb(str(kb_id)))

    @router.get("/documents")
    async def docs(kb_id: UUID, w=protected):
        return ok(w.list_documents(str(kb_id)))

    @router.post("/documents", status_code=202)
    async def upload(
        background: BackgroundTasks,
        file: UploadFile,
        kb_id: UUID = Form(...),
        w=protected,
    ):
        name = (file.filename or "").replace(chr(92), "/").split("/")[-1]
        require(0 < len(name) <= 255, "VALIDATION_ERROR", "文件名无效")
        data = await file.read(ATTACHMENT_LIMIT + 1)
        pending = await asyncio.to_thread(
            w.upload, str(kb_id), name, data, process=False
        )
        background.add_task(w._process_attachment, pending["doc_id"])
        return ok(pending)

    @router.get("/documents/{doc_id}")
    async def document(doc_id: UUID, w=protected):
        return ok(w.get_document(str(doc_id)))

    @router.post("/documents/{doc_id}/retry", status_code=202)
    async def retry(doc_id: UUID, background: BackgroundTasks, w=protected):
        pending, is_chat = w.retry_plan(str(doc_id))
        background.add_task(
            w._index_chat if is_chat else w._process_attachment, str(doc_id)
        )
        return ok(pending)

    @router.delete("/documents/{doc_id}")
    async def delete_doc(doc_id: UUID, w=protected):
        return ok(w.delete_document(str(doc_id)))

    @router.post("/chat/conversations", status_code=201)
    async def create_chat(data=body("ConversationInput"), w=protected):
        return ok(w.create_conversation(data["kb_id"], data["title"]))

    @router.get("/chat/conversations")
    async def chats(kb_id: UUID, w=protected):
        return ok(w.list_conversations(str(kb_id)))

    @router.get("/chat/conversations/{conversation_id}/messages")
    async def history(conversation_id: UUID, w=protected):
        return ok(w.history(str(conversation_id)))

    @router.post("/chat/stream")
    async def stream(data=body("ChatInput"), w=protected):
        conversation_id, question, mode = (
            data["conversation_id"],
            data["question"],
            data["mode"],
        )
        filters = data.get("filters")
        require(conversation_id not in w.busy, "BUSY", "会话生成中")
        scope, raw_history, allowed = w.begin_generation(
            data["kb_id"], conversation_id, mode, filters
        )
        request_id = uid()

        def visible_snapshot():
            result = []
            for row in raw_history:
                view = w._message_view(row)
                view["_filters"] = row["filters"]
                if w.sources_missing(row["kb_id"], view["sources"]):
                    view.update(
                        content="聊天来源已删除，请重新检索。",
                        sources=[],
                        warnings=["SOURCE_DELETED"],
                    )
                result.append(view)
            return result

        async def generate():
            try:
                history = visible_snapshot()
                turns = [history[i : i + 2] for i in range(0, len(history), 2)]
                valid = [
                    pair
                    for pair in turns
                    if len(pair) == 2
                    and pair[-1]["_filters"] == filters
                    and all(
                        source["msg_id"] in allowed
                        for source in pair[-1]["sources"]
                        if source["type"] == "chat"
                    )
                    and not w.sources_missing(scope["kb_id"], pair[-1]["sources"])
                ]
                recent = [
                    dict(role=message["role"], content=message["content"])
                    for pair in valid[-3:]
                    for message in pair
                ]
                query = await w.rag.rewrite(question, recent)
                evidence = (
                    await w.agent.collect(scope, query, question)
                    if mode == "hybrid"
                    else local_evidence(
                        await asyncio.to_thread(
                            w.rag.retrieve, scope, query, filters=filters
                        ),
                        filters,
                    )
                )
                answer = ""
                async for part in w.rag.answer_stream(question, recent, evidence):
                    answer += part
                    yield event("delta", dict(text=part))
                    await asyncio.sleep(0.03)
                yield event("sources", evidence)
                saved = w.save_turn(
                    scope["kb_id"],
                    conversation_id,
                    question,
                    answer,
                    evidence,
                    mode,
                    filters,
                    len(raw_history),
                )
                yield event(
                    "done",
                    dict(
                        conversation_id=conversation_id,
                        message_id=saved["message_id"],
                        request_id=request_id,
                    ),
                )
            except ContractError as exc:
                yield event(
                    "error",
                    dict(code=exc.code, message=exc.message, request_id=request_id),
                )
            except Exception:
                yield event(
                    "error",
                    dict(
                        code="MODEL_UNAVAILABLE",
                        message="生成失败",
                        request_id=request_id,
                    ),
                )
            finally:
                w.busy.discard(conversation_id)

        w.busy.add(conversation_id)
        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )

    def chat_range(data):
        return {
            key: data[key]
            for key in ("source_id", "start_at", "end_at")
            if key in data
        }

    @router.post("/analyze")
    async def analyze(data=body("AnalyzeInput"), w=protected):
        if "source_id" in data:
            return ok(await w.analyze_chat_async(data["kb_id"], chat_range(data)))
        require("doc_id" in data, "VALIDATION_ERROR", "请选择文档或会话")
        return ok(await w.analyze_document_async(data["kb_id"], data["doc_id"]))

    @router.post("/reports", status_code=201)
    async def build_report(data=body("ReportInput"), w=protected):
        return ok(await w.build_report(data))

    @router.get("/reports")
    async def reports(kb_id: UUID, w=protected):
        return ok(w.list_reports(str(kb_id)))

    @router.get("/reports/{report_id}")
    async def report(report_id: UUID, w=protected):
        return ok(w.get_report(str(report_id)))

    @router.get("/reports/{report_id}/download")
    async def download(report_id: UUID, w=protected):
        return Response(
            w.download_report(str(report_id)),
            media_type="text/markdown",
            headers={
                "Content-Disposition": f'attachment; filename="report-{report_id}.md"'
            },
        )

    # ----------------------------------------------------------- chat inbox
    @router.post("/message-sources", status_code=201)
    async def create_source(data=body("MessageSourceInput"), w=protected):
        return ok(
            w.create_source(
                data["kb_id"],
                data["name"].strip(),
                data["kind"],
                data.get("timezone", "Asia/Shanghai"),
            )
        )

    @router.get("/message-sources")
    async def sources(kb_id: UUID, w=protected):
        return ok(w.list_sources(str(kb_id)))

    @router.post("/chat-imports", status_code=202)
    async def import_chat(
        background: BackgroundTasks,
        kb_id: UUID = Form(...),
        source_id: UUID = Form(...),
        text: str | None = Form(None),
        file: UploadFile | None = None,
        w=protected,
    ):
        w.scope(str(kb_id))
        grouped = w.list_sources(str(kb_id))
        require(any(item["source_id"] == str(source_id) for item in grouped))
        require(
            (text is None) != (file is None), "VALIDATION_ERROR", "请粘贴文本或选择一个 TXT"
        )
        if file:
            require(
                (file.filename or "").lower().endswith(".txt"),
                "UNSUPPORTED_TYPE",
                "仅支持 TXT",
            )
            raw = await file.read(2 * 1024 * 1024 + 1)
        else:
            raw = text.encode()
        require(len(raw) <= 2 * 1024 * 1024, "FILE_TOO_LARGE", "联调版聊天文本最多 2 MiB")
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeError as exc:
            raise ContractError("VALIDATION_ERROR", "请使用 UTF-8 编码") from exc
        pending = await asyncio.to_thread(
            w.import_chat,
            str(kb_id),
            str(source_id),
            content,
            process=False,
        )
        background.add_task(w._index_chat, pending["doc_id"])
        return ok(pending)

    @router.get("/chat-messages")
    async def chat_messages(
        kb_id: UUID,
        source_id: UUID,
        sender: str | None = Query(None, min_length=1, max_length=255),
        start_at: AwareDatetime | None = None,
        end_at: AwareDatetime | None = None,
        w=protected,
    ):
        filters = {"source_id": str(source_id)}
        if sender is not None:
            filters["sender"] = sender
        if start_at:
            filters["start_at"] = start_at.isoformat()
        if end_at:
            filters["end_at"] = end_at.isoformat()
        return ok(w.select(w.scope(str(kb_id)), filters))

    @router.get("/chat-messages/{msg_id}/context")
    async def context(
        msg_id: UUID,
        kb_id: UUID,
        source_id: UUID,
        radius: int = Query(2, ge=0, le=10),
        w=protected,
    ):
        rows = w.select(w.scope(str(kb_id)), {"source_id": str(source_id)})
        position = next(
            (index for index, row in enumerate(rows) if row["msg_id"] == str(msg_id)),
            None,
        )
        require(position is not None)
        return ok(
            {
                "focus_id": str(msg_id),
                "messages": rows[
                    max(0, position - radius) : position + radius + 1
                ],
            }
        )

    @router.post("/task-suggestions")
    async def suggestions(data=body("SuggestionInput"), w=protected):
        return ok(w.suggest_tasks(data))

    @router.post("/reminders", status_code=201)
    async def confirm(response: Response, data=body("ReminderInput"), w=protected):
        item, created = w.create_reminder(data, datetime.now(UTC))
        if not created:
            response.status_code = 200
        return ok(item)

    @router.get("/reminders")
    async def list_reminders(
        kb_id: UUID,
        view: str | None = Query(None, pattern="^due$"),
        status: str | None = Query(None, pattern="^(pending|completed|cancelled)$"),
        start_at: AwareDatetime | None = None,
        end_at: AwareDatetime | None = None,
        w=protected,
    ):
        require(
            not start_at or not end_at or start_at < end_at,
            "VALIDATION_ERROR",
            "时间范围无效",
        )
        return ok(
            w.list_reminders(
                str(kb_id),
                datetime.now(UTC),
                view=view,
                status=status,
                start_at=start_at,
                end_at=end_at,
            )
        )

    @router.patch("/reminders/{reminder_id}")
    async def update_reminder(
        reminder_id: UUID, data=body("ReminderPatch"), w=protected
    ):
        return ok(w.update_reminder(str(reminder_id), data, datetime.now(UTC)))

    return router
