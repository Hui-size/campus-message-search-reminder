import asyncio
import json
import secrets
from hashlib import scrypt
from time import monotonic
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from jsonschema import Draft202012Validator, FormatChecker

from app.agent.report_digest import download_headers
from app.agent.reports import readable_report
from app.contracts import ContractError
from app.core.config import SPEC, now, uid
from app.db.memory import require
from app.rag.chat import question_scopes
from app.rag.qa import prepare_answer
from app.services.workspace import Workspace

router = APIRouter(prefix="/api")
accounts, tokens = {}, {}


def ok(data):
    return dict(code="OK", message="成功", request_id=uid(), data=data)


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
                not isinstance(v, str) or v.strip() or k in {"assignee", "location"}
                for k, v in payload.items()
            ),
            "VALIDATION_ERROR",
            "请检查输入字段和长度",
        )
        return payload

    return Depends(parse)


def session(request: Request):
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    workspace, expires = tokens.get(token, (None, 0))
    require(
        scheme.lower() == "bearer" and expires > monotonic(),
        "UNAUTHORIZED",
        "请重新登录",
    )
    return workspace


auth = Depends(session)
credentials = body("Credentials")


def digest(password, salt):
    return scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)


@router.post("/auth/register", status_code=201)
async def register(data=credentials):
    username = data["username"].strip()
    key = username.casefold()
    salt = secrets.token_bytes(16)
    hashed = await asyncio.to_thread(digest, data["password"], salt)
    require(key not in accounts, "USERNAME_TAKEN", "用户名已存在")
    w = Workspace(username)
    accounts[key] = salt, hashed, w
    return ok(w.repo.user)


@router.post("/auth/login")
async def login(data=credentials):
    account = accounts.get(data["username"].strip().casefold())
    require(account, "UNAUTHORIZED", "用户名或密码错误")
    salt, hashed, w = account
    require(
        secrets.compare_digest(
            hashed, await asyncio.to_thread(digest, data["password"], salt)
        ),
        "UNAUTHORIZED",
        "用户名或密码错误",
    )
    token = secrets.token_urlsafe(32)
    tokens[token] = w, monotonic() + 7200
    return ok(
        dict(access_token=token, token_type="Bearer", expires_in=7200, user=w.repo.user)
    )


@router.get("/auth/me")
async def me(w=auth):
    return ok(w.repo.user)


@router.get("/kbs")
async def kbs(w=auth):
    return ok(list(w.repo.kbs.values())[::-1])


@router.post("/kbs", status_code=201)
async def create_kb(data=body("KBInput"), w=auth):
    name = data["name"].strip()
    require(
        not any(k["name"].casefold() == name.casefold() for k in w.repo.kbs.values()),
        "KB_NAME_TAKEN",
        "知识库名称重复",
    )
    k = uid()
    w.repo.kbs[k] = dict(
        kb_id=k,
        user_id=w.repo.user["user_id"],
        name=name,
        description=data.get("description", ""),
        status="active",
        created_at=now(),
        updated_at=now(),
    )
    return ok(w.repo.kbs[k])


@router.get("/kbs/{kb_id}")
async def kb(kb_id: UUID, w=auth):
    w.repo.scope(str(kb_id))
    return ok(w.repo.kbs[str(kb_id)])


def available(w, k):
    require(
        not any(
            d["kb_id"] == k and d["status"] in ("pending", "indexing", "parsing")
            for d in w.repo.docs.values()
        ),
        "BUSY",
        "资料处理中，请稍后再试",
    )
    require(
        not any(w.repo.chats[i]["kb_id"] == k for i in w.busy),
        "BUSY",
        "生成中，请稍后再试",
    )


@router.delete("/kbs/{kb_id}")
async def delete_kb(kb_id: UUID, w=auth):
    k = str(kb_id)
    w.repo.scope(k)
    available(w, k)
    for i, d in list(w.repo.docs.items()):
        if d["kb_id"] == k:
            w.remove(i)
    for table in (w.repo.chats, w.repo.reports):
        for i, d in list(table.items()):
            if d["kb_id"] == k:
                for turn in w.repo.messages.pop(i, []):
                    w.turn_filters.pop(turn["message_id"], None)
                del table[i]
    w.inbox.clear(k)
    w.reminders.clear(k)
    del w.repo.kbs[k]
    return ok({"deleted": True})


def listing(w, kb_id, table):
    w.repo.scope(str(kb_id))
    return [d for d in reversed(table.values()) if d["kb_id"] == str(kb_id)]


@router.get("/documents")
async def docs(kb_id: UUID, w=auth):
    return ok(listing(w, kb_id, w.repo.docs))


@router.post("/documents", status_code=202)
async def upload(file: UploadFile, kb_id: UUID = Form(...), w=auth):
    key = dict(w.repo.scope(str(kb_id)), doc_id=uid())
    name = (file.filename or "").replace(chr(92), "/").split("/")[-1]
    require(0 < len(name) <= 255, "VALIDATION_ERROR", "文件名无效")
    saved = w.documents.save_upload(key, name, file.file)
    doc = dict(
        key,
        filename=name,
        size_bytes=saved["size_bytes"],
        created_at=now(),
        updated_at=now(),
        status="pending",
        error_code=None,
        error_message=None,
    )
    w.repo.docs[key["doc_id"]] = doc.copy()
    w.process(key)
    return ok(doc)


@router.get("/documents/{doc_id}")
async def document(doc_id: UUID, w=auth):
    w.repo.key(str(doc_id))
    return ok(w.repo.docs[str(doc_id)])


async def run_index(w, doc_id):
    try:
        await asyncio.to_thread(w.index_chat, doc_id)
    except ContractError:
        # 202 acknowledges receipt. The document endpoint exposes the stored error.
        if w.repo.docs.get(doc_id, {}).get("status") != "failed":
            raise


@router.post("/documents/{doc_id}/retry", status_code=202)
async def retry(doc_id: UUID, w=auth):
    key = w.repo.key(str(doc_id))
    doc = w.repo.docs[str(doc_id)]
    require(doc["status"] == "failed", "DOC_NOT_READY", "仅可重试失败文档")
    if str(doc_id) in w.inbox.batches:
        doc.update(status="pending")
        await run_index(w, str(doc_id))
    else:
        w.process(key)
    return ok(dict(doc, status="pending", error_code=None, error_message=None))


@router.delete("/documents/{doc_id}")
async def delete_doc(doc_id: UUID, w=auth):
    available(w, w.repo.key(str(doc_id))["kb_id"])
    w.remove(str(doc_id))
    return ok({"deleted": True})


@router.post("/chat/conversations", status_code=201)
async def create_chat(data=body("ConversationInput"), w=auth):
    c = uid()
    w.repo.chats[c] = dict(
        w.repo.scope(data["kb_id"]),
        title=data["title"],
        conversation_id=c,
        created_at=now(),
        updated_at=now(),
    )
    w.repo.messages[c] = []
    return ok(w.repo.chats[c])


@router.get("/chat/conversations")
async def chats(kb_id: UUID, w=auth):
    return ok(
        sorted(
            listing(w, kb_id, w.repo.chats), key=lambda c: c["updated_at"], reverse=True
        )
    )


@router.delete("/chat/conversations/{conversation_id}")
async def delete_conversation(conversation_id: UUID, w=auth):
    cid = str(conversation_id)
    require(cid in w.repo.chats)
    require(cid not in w.busy, "BUSY", "会话生成中")
    for message in w.repo.messages.pop(cid, []):
        w.turn_filters.pop(message["message_id"], None)
    del w.repo.chats[cid]
    return ok({"deleted": True})


@router.get("/chat/conversations/{conversation_id}/messages")
async def messages(conversation_id: UUID, w=auth):
    require(str(conversation_id) in w.repo.chats)
    return ok([visible_record(w, msg) for msg in w.repo.messages[str(conversation_id)]])


def visible_record(w, record):
    if any(
        s["type"] == "chat" and s["msg_id"] not in w.inbox.messages
        for s in record["sources"]
    ):
        key = "markdown" if "markdown" in record else "content"
        return {
            **record,
            key: "聊天来源已删除，请重新检索。",
            "sources": [],
            "warnings": ["SOURCE_DELETED"],
        }
    return readable_report(record) if "markdown" in record else record


def event(name, data):
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/chat/stream")
async def stream(data=body("ChatInput"), w=auth):
    c, q, mode = data["conversation_id"], data["question"], data["mode"]
    scope = w.repo.scope(data["kb_id"])
    require(w.repo.chats.get(c, {}).get("kb_id") == scope["kb_id"])
    require(c not in w.busy, "BUSY", "会话生成中")
    filters = data.get("filters")
    allowed = {}
    if filters is not None:
        require(mode == "local", "VALIDATION_ERROR", "筛选问答仅支持本地模式")
        allowed = {row["msg_id"]: row["sender"] for part in question_scopes(filters)
                   for row in w.inbox.select(scope, part)}
    history = w.repo.messages[c]
    request_id = uid()

    async def generate():
        try:
            turns = [history[i : i + 2] for i in range(0, len(history), 2)]
            valid = [
                pair
                for pair in turns
                if w.turn_filters.get(pair[-1]["message_id"]) == filters
                and all(
                    s["msg_id"] in allowed
                    for s in pair[-1]["sources"]
                    if s["type"] == "chat"
                )
                and all(
                    s.get("doc_id") in w.repo.docs
                    for s in pair[-1]["sources"]
                    if s["type"] == "local"
                )
            ]
            recent = [
                dict(role=m["role"], content=m["content"])
                for pair in valid[-3:]
                for m in pair
            ]
            tools = {}
            evidence, stream_parts = await prepare_answer(
                w, w.inbox, scope, q, recent, filters, mode, tools, names=set(allowed.values())
            )
            answer = ""
            async for part in stream_parts:
                answer += part
                yield event("delta", dict(text=part))
                await asyncio.sleep(0.03)
            yield event("sources", evidence)
            pair = [
                dict(
                    conversation_id=c,
                    message_id=uid(),
                    mode=mode,
                    created_at=now(),
                    seq=len(history) + index,
                    role=role,
                    content=text,
                    **refs,
                )
                for index, (role, text, refs) in enumerate(
                    [
                        ("user", q, dict(sources=[], warnings=[])),
                        ("assistant", answer, evidence),
                    ],
                    1,
                )
            ]
            if filters is not None:
                w.turn_filters[pair[-1]["message_id"]] = filters
            history.extend(pair)
            w.repo.chats[c]["updated_at"] = now()
            if tools:
                yield event("tools", tools)
            yield event(
                "done",
                dict(
                    conversation_id=c,
                    message_id=pair[-1]["message_id"],
                    request_id=request_id,
                ),
            )
        except ContractError as exc:
            yield event(
                "error", dict(code=exc.code, message=exc.message, request_id=request_id)
            )
        except Exception:
            yield event(
                "error",
                dict(
                    code="MODEL_UNAVAILABLE", message="生成失败", request_id=request_id
                ),
            )
        finally:
            w.busy.discard(c)

    w.busy.add(c)
    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )


def chat_range(data):
    return {k: data[k] for k in ("source_id", "start_at", "end_at") if k in data}


@router.post("/analyze")
async def analyze(data=body("AnalyzeInput"), w=auth):
    if "source_id" in data:
        return ok(
            await w.agent.analyze_chat(w.repo.scope(data["kb_id"]), chat_range(data))
        )
    key = w.repo.key(data["doc_id"])
    require(data["kb_id"] == key["kb_id"])
    require(
        data["doc_id"] not in w.inbox.batches,
        "DOC_NOT_READY",
        "聊天摘要尚未接入，请在消息中心查看原文",
    )
    return ok(await w.agent.analyze(key))


@router.post("/reports", status_code=201)
async def build_report(data=body("ReportInput"), w=auth):
    draft = await w.agent.build_report(
        w.repo.scope(data["kb_id"]),
        data["topic"],
        data["mode"],
        filters=chat_range(data) or None,
    )
    r = uid()
    w.repo.reports[r] = dict(data, **draft, report_id=r, created_at=now())
    return ok(w.repo.reports[r])


@router.get("/reports")
async def reports(kb_id: UUID, w=auth):
    return ok([visible_record(w, r) for r in listing(w, kb_id, w.repo.reports)])


@router.get("/reports/{report_id}")
async def report(report_id: UUID, w=auth):
    require(str(report_id) in w.repo.reports)
    return ok(visible_record(w, w.repo.reports[str(report_id)]))


@router.get("/reports/{report_id}/download")
async def download(report_id: UUID, w=auth):
    require(str(report_id) in w.repo.reports)
    report = visible_record(w, w.repo.reports[str(report_id)])
    raw = w.agent.export_markdown(report["markdown"])
    return Response(
        raw,
        media_type="text/markdown",
        headers=download_headers(report["topic"]),
    )
