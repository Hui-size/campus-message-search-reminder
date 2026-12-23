"""Persistent backend acceptance tests.

These tests use a file-backed SQLite database so restart and concurrent writes
exercise the same SQLAlchemy transaction code as MySQL.  They do not claim to
replace the separate real-MySQL migration check.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import select

from app.core.config import SPEC
from app.core.settings import Settings
from app.main import create_app

TEXT = (
    (
        Path(__file__).resolve().parents[2]
        / "tests/chat-demo.txt"
    )
    .read_text(encoding="utf8")
    .strip()
)
SECRET = "persistent-test-secret-at-least-32-bytes"


def settings(tmp_path: Path, *, name="app.db") -> Settings:
    return Settings(
        mode="sqlite",
        database_url=f"sqlite+pysqlite:///{(tmp_path / name).as_posix()}",
        session_secret=SECRET,
        storage_dir=tmp_path / "storage",
        token_ttl_seconds=7200,
    )


def schema(operation, status):
    return operation["responses"].get(
        str(status), operation["responses"]["default"]
    )["content"]


class Api:
    """Call the real HTTP app and validate successful bodies against OpenAPI."""

    def __init__(self, client: TestClient):
        self.client = client

    def call(self, method, path, status=200, **kwargs):
        response = self.client.request(method, "/api/" + path, **kwargs)
        assert response.status_code == status, response.text
        pattern = response.request.url.path
        for part in pattern.split("/"):
            if len(part) == 36:
                prefix = pattern.split(part)[0]
                pattern = next(
                    item
                    for item in SPEC["paths"]
                    if item.startswith(prefix + "{")
                    and item.count("/") == pattern.count("/")
                )
                break
        operation = SPEC["paths"][pattern][method.lower()]
        media = response.headers["content-type"].split(";")[0]
        contract = schema(operation, status)[media]["schema"]
        result = response.json() if media == "application/json" else response.text

        def validate(item, value):
            Draft202012Validator(
                {"components": SPEC["components"], "allOf": [item]},
                format_checker=FormatChecker(),
            ).validate(value)

        validate(contract, result)
        if media == "text/event-stream":
            events = []
            for frame in result.strip().split("\n\n"):
                name, line = frame.splitlines()
                name = name[7:]
                validate(SPEC["x-sse-events"][name], json.loads(line[6:]))
                events.append(name)
            assert events[-2:] == ["sources", "done"]
        if status < 300 and isinstance(result, dict):
            return result.get("data", result)
        return result


def account(api: Api, prefix="user") -> tuple[dict, str]:
    credentials = dict(username=prefix + uuid4().hex[:10], password="example123")
    api.call("POST", "auth/register", 201, json=credentials)
    token = api.call("POST", "auth/login", json=credentials)["access_token"]
    api.client.headers["Authorization"] = "Bearer " + token
    return credentials, token


def scope(api: Api, kb_id: str, name="课程群"):
    return dict(kb_id=kb_id) | api.call(
        "POST",
        "message-sources",
        201,
        json=dict(kb_id=kb_id, name=name, kind="group"),
    )


def test_full_contract_restart_and_cleanup(tmp_path):
    app_settings = settings(tmp_path)
    with TestClient(create_app(settings=app_settings)) as raw:
        api = Api(raw)
        api.call("GET", "auth/me", 401)
        credentials, token = account(api)
        assert api.call("GET", "auth/me")["username"] == credentials["username"]
        kb = api.call("POST", "kbs", 201, json={"name": "课程甲"})
        kb_id = kb["kb_id"]
        assert api.call("GET", "kbs")[0] == api.call("GET", "kbs/" + kb_id)

        attachment = api.call(
            "POST",
            "documents",
            202,
            data={"kb_id": kb_id},
            files={"file": ("资料.txt", "附件正文：项目报告 PDF 模板".encode())},
        )
        attachment_id = attachment["doc_id"]
        assert attachment["status"] == "pending"
        assert api.call("GET", "documents/" + attachment_id)["status"] == "ready"
        duplicate = api.call(
            "POST",
            "documents",
            409,
            data={"kb_id": kb_id},
            files={"file": ("副本.txt", "附件正文：项目报告 PDF 模板".encode())},
        )
        assert duplicate["code"] == "DUPLICATE_DOCUMENT"
        conversation = api.call(
            "POST",
            "chat/conversations",
            201,
            json={"kb_id": kb_id, "title": "课程问答"},
        )
        conversation_id = conversation["conversation_id"]
        assert api.call("GET", "chat/conversations", params={"kb_id": kb_id})[0]["conversation_id"] == conversation_id
        chat = dict(
            kb_id=kb_id,
            conversation_id=conversation_id,
            question="报告模板",
            mode="hybrid",
        )
        assert "模拟回答" in api.call("POST", "chat/stream", json=chat)
        history_path = f"chat/conversations/{conversation_id}/messages"
        assert len(api.call("GET", history_path)) == 2
        report = api.call(
            "POST",
            "reports",
            201,
            json=dict(kb_id=kb_id, topic="课程资料", mode="local"),
        )
        assert api.call("GET", "reports/" + report["report_id"])["markdown"]
        assert api.call("GET", "reports", params={"kb_id": kb_id})[0]["report_id"] == report["report_id"]
        assert api.call("GET", f"reports/{report['report_id']}/download") == report["markdown"]

        chat_scope = scope(api, kb_id)
        assert api.call("GET", "message-sources", params={"kb_id": kb_id})[0]["source_id"] == chat_scope["source_id"]
        batch = api.call(
            "POST",
            "chat-imports",
            202,
            data=dict(kb_id=kb_id, source_id=chat_scope["source_id"], text=TEXT),
        )
        assert batch["status"] == "pending"
        doc_path = "documents/" + batch["doc_id"]
        assert api.call("GET", doc_path)["status"] == "ready"
        rows = api.call(
            "GET",
            "chat-messages",
            params=dict(kb_id=kb_id, source_id=chat_scope["source_id"]),
        )
        assert len(rows) == 5
        context = api.call(
            "GET",
            f"chat-messages/{rows[3]['msg_id']}/context",
            params=dict(
                kb_id=kb_id,
                source_id=chat_scope["source_id"],
                radius=1,
            ),
        )
        assert context["messages"] == rows[2:]
        suggestions = api.call(
            "POST",
            "task-suggestions",
            json=dict(kb_id=kb_id, source_id=chat_scope["source_id"], msg_ids=[row["msg_id"] for row in rows]),
        )
        assert suggestions[0]["evidence_ids"] == [
            rows[0]["msg_id"],
            rows[2]["msg_id"],
            rows[3]["msg_id"],
        ]

        expires = "2099-12-28T18:00:00+08:00"
        remind = "2099-12-28T17:00:00+08:00"
        request_id = str(uuid4())
        payload = dict(
            kb_id=kb_id,
            request_id=request_id,
            title="蓝组报告",
            assignee="蓝组",
            location="学习通",
            evidence_ids=[row["msg_id"] for row in rows],
            due_at=expires,
            remind_at=remind,
        )
        task = api.call("POST", "reminders", 201, json=payload)
        assert api.call("POST", "reminders", json=payload) == task
        assert api.call("POST", "reminders", 409, json=dict(payload, title="不同"))["code"] == "REQUEST_CONFLICT"
        assert api.call("GET", "reminders", params={"kb_id": kb_id}) == [task]
        assert api.call("POST", "analyze", json=dict(kb_id=kb_id, source_id=chat_scope["source_id"]))["source_id"] == chat_scope["source_id"]
        assert api.call("POST", "analyze", json=dict(kb_id=kb_id, doc_id=attachment_id))["summary"]
        weekly = api.call("POST", "reports", 201, json=dict(kb_id=kb_id, source_id=chat_scope["source_id"], mode="local", topic="周报"))
        assert weekly["sources"][0]["type"] == "chat"

        # A filtered follow-up sees only the authorized source and the exact
        # filters are stored with both messages of that turn.
        filtered = dict(
            chat,
            question="报告后来改到几点",
            mode="local",
            filters=dict(source_id=chat_scope["source_id"], sender="张老师"),
        )
        filtered_text = api.call("POST", "chat/stream", json=filtered)
        assert rows[3]["msg_id"] in filtered_text
        assert "2026-12-22 09:00 张老师" in filtered_text
        assert "林同学" not in filtered_text
        persisted = api.call("GET", history_path)
        assert len(persisted) == 4
        from app.db.tables import messages as ai_messages

        with raw.app.state.database.read() as connection:
            stored_filters = connection.execute(
                select(ai_messages.c.filters)
                .where(ai_messages.c.conversation_id == conversation_id)
                .order_by(ai_messages.c.seq)
            ).scalars().all()
        assert stored_filters[:2] == [None, None]
        assert stored_filters[2:] == [filtered["filters"], filtered["filters"]]

    # A new process/app instance, same database and signing secret. The signed
    # bearer token, account, KB, document, history, report and reminder survive.
    with TestClient(create_app(settings=app_settings)) as raw:
        api = Api(raw)
        raw.headers["Authorization"] = "Bearer " + token
        assert api.call("GET", "auth/me")["username"] == credentials["username"]
        assert len(api.call("GET", "kbs")) == 1
        assert api.call("GET", doc_path)["status"] == "ready"
        assert len(api.call("GET", history_path)) == 4
        assert api.call("GET", "reminders", params={"kb_id": kb_id})[0]["reminder_id"] == task["reminder_id"]
        assert api.call("GET", f"reports/{report['report_id']}")["report_id"] == report["report_id"]
        assert len(api.call("GET", "chat-messages", params=dict(kb_id=kb_id, source_id=chat_scope["source_id"]))) == 5
        assert api.call("POST", "analyze", json=dict(kb_id=kb_id, doc_id=attachment_id))["summary"]

        # Delete source batch: old citations no longer leak and confirmed task
        # remains with a source_missing flag. A fresh confirmation is rejected.
        api.call("DELETE", doc_path)
        missing = api.call("GET", "reminders", params={"kb_id": kb_id})[0]
        assert missing["source_missing"] is True
        assert "聊天来源已删除" in api.call("GET", history_path)[3]["content"]
        assert "聊天来源已删除" in api.call("GET", "reports/" + weekly["report_id"])["markdown"]
        assert api.call("POST", "reminders", 409, json=dict(payload, request_id=str(uuid4())))["code"] == "EVIDENCE_EXPIRED"
        assert not api.call("GET", "chat-messages", params=dict(kb_id=kb_id, source_id=chat_scope["source_id"]))

        # Completion is independent from read state; cancellation and completion
        # both stop due reminders, while optimistic versions reject stale writes.
        past_due = "2001-01-01T01:00:00Z"
        past_remind = "2000-12-31T23:00:00Z"
        live_scope = scope(api, kb_id, "另一个群")
        api.call("POST", "chat-imports", 202, data=dict(kb_id=kb_id, source_id=live_scope["source_id"], text=TEXT.replace("2026-12", "2027-12")))
        live_rows = api.call("GET", "chat-messages", params=dict(kb_id=kb_id, source_id=live_scope["source_id"]))
        second = dict(payload, request_id=str(uuid4()), title="历史任务", evidence_ids=[live_rows[0]["msg_id"]], due_at=past_due, remind_at=past_remind, confirm_past=True)
        historical = api.call("POST", "reminders", 201, json=second)
        assert historical["overdue"] and historical["is_due"]
        rid = historical["reminder_id"]
        read = api.call("PATCH", "reminders/" + rid, json={"version": 1, "read": True})
        assert read["read_at"] and read["status"] == "pending" and read["is_due"]
        completed = api.call("PATCH", "reminders/" + rid, json={"version": 2, "status": "completed"})
        assert not completed["is_due"]
        assert api.call("PATCH", "reminders/" + rid, 409, json={"version": 2, "status": "cancelled"})["code"] == "VERSION_CONFLICT"
        assert api.call("DELETE", "kbs/" + kb_id)["deleted"]
        assert not api.call("GET", "kbs")


def test_isolation_bad_import_and_concurrent_confirmation(tmp_path):
    app_settings = settings(tmp_path)
    with TestClient(create_app(settings=app_settings)) as raw:
        api = Api(raw)
        _, owner_token = account(api, "owner")
        kb = api.call("POST", "kbs", 201, json={"name": "同名库"})["kb_id"]
        chat_scope = scope(api, kb)
        # A bad line rejects the complete batch: no document or messages appear.
        bad = TEXT + "\n2026-02-30 10:00 | 李 | 无效日期"
        assert api.call("POST", "chat-imports", 422, data=dict(kb_id=kb, source_id=chat_scope["source_id"], text=bad))["code"] == "VALIDATION_ERROR"
        assert api.call("GET", "documents", params={"kb_id": kb}) == []
        assert api.call("GET", "chat-messages", params=dict(kb_id=kb, source_id=chat_scope["source_id"])) == []
        api.call("POST", "chat-imports", 202, data=dict(kb_id=kb, source_id=chat_scope["source_id"], text=TEXT))
        assert api.call("POST", "chat-imports", 409, data=dict(kb_id=kb, source_id=chat_scope["source_id"], text=TEXT))["code"] == "DUPLICATE_DOCUMENT"
        rows = api.call("GET", "chat-messages", params=dict(kb_id=kb, source_id=chat_scope["source_id"]))
        report = api.call("POST", "reports", 201, json=dict(kb_id=kb, source_id=chat_scope["source_id"], mode="local", topic="周报"))
        conv = api.call("POST", "chat/conversations", 201, json=dict(kb_id=kb, title="私有对话"))

        # Another account with the same KB display name cannot address any ID
        # owned by the first account, including guessable download paths.
        _, other_token = account(api, "other")
        other_kb = api.call("POST", "kbs", 201, json={"name": "同名库"})["kb_id"]
        assert other_kb != kb
        assert api.call("GET", "kbs/" + kb, 404)["code"] == "NOT_FOUND"
        assert api.call("GET", "documents", params={"kb_id": kb}, status=404)["code"] == "NOT_FOUND"
        assert api.call("GET", "chat-messages", params=dict(kb_id=kb, source_id=chat_scope["source_id"]), status=404)["code"] == "NOT_FOUND"
        assert api.call("GET", f"chat/conversations/{conv['conversation_id']}/messages", 404)["code"] == "NOT_FOUND"
        assert api.call("GET", f"reports/{report['report_id']}/download", 404)["code"] == "NOT_FOUND"

        raw.headers["Authorization"] = "Bearer " + owner_token
        payload = dict(
            kb_id=kb,
            request_id=str(uuid4()),
            title="并发确认",
            evidence_ids=[rows[0]["msg_id"]],
            due_at="2099-12-28T18:00:00+08:00",
            remind_at="2099-12-28T17:00:00+08:00",
        )
        # One signed token may be used concurrently. The unique key and write
        # transaction must still produce exactly one reminder row.
        def confirm_once(_):
            with TestClient(create_app(settings=app_settings)) as each:
                each.headers["Authorization"] = "Bearer " + owner_token
                response = each.post("/api/reminders", json=payload)
                assert response.status_code in (200, 201), response.text
                return response.json()["data"]

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(confirm_once, range(4)))
        assert len({item["reminder_id"] for item in results}) == 1
        assert len(api.call("GET", "reminders", params={"kb_id": kb})) == 1

        raw.headers["Authorization"] = "Bearer " + other_token
        other_scope = scope(api, other_kb)
        api.call("POST", "chat-imports", 202, data=dict(kb_id=other_kb, source_id=other_scope["source_id"], text=TEXT))
        assert len(api.call("GET", "chat-messages", params=dict(kb_id=other_kb, source_id=other_scope["source_id"]))) == 5
        owner_reminder = results[0]
        assert api.call("PATCH", "reminders/" + owner_reminder["reminder_id"], 404, json={"version": 1, "status": "completed"})["code"] == "NOT_FOUND"
        assert api.call("GET", "reminders", params={"kb_id": kb}, status=404)["code"] == "NOT_FOUND"


def test_unfiltered_turn_stores_sql_null_for_mysql_check(tmp_path):
    """MySQL rejects JSON literal null in messages_chk_4; store real SQL NULL."""
    from app.db.tables import messages as ai_messages

    assert ai_messages.c.filters.type.none_as_null is True
    with TestClient(create_app(settings=settings(tmp_path))) as raw:
        api = Api(raw)
        account(api)
        kb_id = api.call("POST", "kbs", 201, json={"name": "未筛选问答"})["kb_id"]
        conversation_id = api.call(
            "POST",
            "chat/conversations",
            201,
            json={"kb_id": kb_id, "title": "普通问答"},
        )["conversation_id"]
        api.call(
            "POST",
            "chat/stream",
            json=dict(
                kb_id=kb_id,
                conversation_id=conversation_id,
                question="没有筛选条件",
                mode="local",
            ),
        )
        with raw.app.state.database.read() as connection:
            stored = connection.execute(
                select(ai_messages.c.filters.is_(None), ai_messages.c.role)
                .where(ai_messages.c.conversation_id == conversation_id)
                .order_by(ai_messages.c.seq)
            ).all()
        # ``IS NULL`` deliberately distinguishes SQL NULL from the JSON text
        # literal "null", matching MySQL's JSON_TYPE/CHECK behaviour.
        assert stored == [(True, "user"), (True, "assistant")]


def test_retry_and_interrupted_recovery(tmp_path):
    from app.contracts import ContractError
    from app.db.tables import documents
    from sqlalchemy import update

    app_settings = settings(tmp_path)
    app = create_app(settings=app_settings)
    database = app.state.database
    with TestClient(app) as raw:
        api = Api(raw)
        _, token = account(api)
        raw.headers["Authorization"] = "Bearer " + token
        kb = api.call("POST", "kbs", 201, json={"name": "恢复"})["kb_id"]
        chat_scope = scope(api, kb)

        # Simulate a process stopped after staging an indexing batch.
        from app.services.persistent import PersistentWorkspace, load_user

        user = load_user(database, api.call("GET", "auth/me")["user_id"])
        workspace = PersistentWorkspace(database, user)
        calls = []
        real_index = workspace.rag.index_documents
        def fail_once(key, chunks):
            calls.append([item["chunk_id"] for item in chunks])
            if len(calls) == 1:
                raise ContractError("INDEX_UNAVAILABLE", "测试索引不可用")
            return real_index(key, chunks)
        workspace.rag.index_documents = fail_once
        workspace.import_chat(kb, chat_scope["source_id"], TEXT)
        failed = api.call("GET", "documents", params={"kb_id": kb})[0]
        assert failed["status"] == "failed" and failed["error_code"] == "INDEX_UNAVAILABLE"
        assert not api.call("GET", "chat-messages", params=dict(kb_id=kb, source_id=chat_scope["source_id"]))
        retried = workspace.retry_document(failed["doc_id"])
        assert retried["status"] == "pending"
        assert api.call("GET", "documents/" + failed["doc_id"])["status"] == "ready"
        assert len(calls) == 2 and calls[0] == calls[1]
        assert api.call("POST", f"documents/{failed['doc_id']}/retry", 409)["code"] == "DOC_NOT_READY"

        # A batch left pending/indexing at startup is made an explicit,
        # retryable failure rather than silently disappearing.
        with database.write() as connection:
            connection.execute(
                update(documents)
                .where(documents.c.doc_id == failed["doc_id"])
                .values(status="indexing")
            )
        count = database.recover_interrupted()
        assert count == 1
        assert api.call("GET", "documents/" + failed["doc_id"])["error_code"] == "INTERRUPTED"
        assert api.call("POST", f"documents/{failed['doc_id']}/retry", 202)["status"] == "pending"


def test_grouped_chat_mapping_after_restart(tmp_path):
    from app.db.tables import chunk_messages, chunks
    from app.services.persistent import PersistentWorkspace, load_user

    config = settings(tmp_path)
    long_body = "甲" * 500 + "乙" * 500 + "尾"
    text = (
        "2026-12-21 10:03 | 老师 | 交到学习通\n格式为 PDF\n"
        "2026-12-21 10:00 | 老师 | 提交报告\n"
        "2026-12-21 10:00 | 学生 | 私人内容\n"
        "2026-12-21 10:34 | 老师 | 第二段\n"
        "2026-12-21 10:35 | 老师 | " + long_body
    )
    with TestClient(create_app(settings=config)) as raw:
        api = Api(raw)
        account(api)
        user_id = api.call("GET", "auth/me")["user_id"]
        kb = api.call("POST", "kbs", 201, json={"name": "分组"})["kb_id"]
        source = scope(api, kb)["source_id"]
        doc = api.call("POST", "chat-imports", 202,
                       data=dict(kb_id=kb, source_id=source, text=text))

    app = create_app(settings=config)
    with TestClient(app):
        db = app.state.database
        w = PersistentWorkspace(db, load_user(db, user_id))
        key = w.scope(kb)
        filters = dict(source_id=source)
        rows = w.select(key, filters)
        pairs = w.candidates(key, filters)
        with db.read() as conn:
            blocks = conn.execute(select(chunks).order_by(chunks.c.chunk_index)).mappings().all()
            links = conn.execute(select(chunk_messages).where(
                chunk_messages.c.chunk_id == blocks[0]["chunk_id"]
            ).order_by(chunk_messages.c.position)).mappings().all()
        assert [b["text"] for b in blocks] == [
            "提交报告\n私人内容\n交到学习通\n格式为 PDF", "第二段",
            "甲" * 500, "乙" * 500, "尾",
        ]
        assert [(link["position"], link["msg_id"]) for link in links] == [
            (i, row["msg_id"]) for i, row in enumerate(rows[:3])
        ]
        assert [c["chunk_index"] for c, _ in pairs] == [0, 0, 0, 1, 2, 3, 4]
        assert all(c["text"] == s["excerpt"] for c, s in pairs)
        assert {s["msg_id"] for _, s in pairs[4:]} == {rows[-1]["msg_id"]}
        assert "".join(s["excerpt"] for _, s in pairs[4:]) == long_body
        narrow = dict(filters, sender="老师", end_at="2026-12-21T02:03:00Z")
        assert w.candidates(key, narrow) == pairs[:1]
        assert not w.rag.retrieve(key, "私人内容", filters=narrow)
        w.delete_document(doc["doc_id"])
        assert not w.candidates(key, filters)
        with db.read() as conn:
            assert not conn.execute(select(chunk_messages)).first()
            assert not conn.execute(select(chunks)).first()


def test_old_attachment_parse_failure_is_retryable(tmp_path):
    with TestClient(create_app(settings=settings(tmp_path))) as raw:
        api = Api(raw)
        account(api)
        kb = api.call("POST", "kbs", 201, json={"name": "附件"})["kb_id"]
        failed = api.call(
            "POST",
            "documents",
            202,
            data={"kb_id": kb},
            files={"file": ("broken.pdf", b"not a pdf")},
        )
        stored = api.call("GET", "documents/" + failed["doc_id"])
        assert stored["status"] == "failed" and stored["error_code"] == "PARSE_FAILED"
        assert api.call("POST", f"documents/{failed['doc_id']}/retry", 202)["status"] == "pending"
        assert api.call("GET", "documents/" + failed["doc_id"])["status"] == "failed"


def test_username_case_and_reminder_time_canonicalization(tmp_path):
    with TestClient(create_app(settings=settings(tmp_path))) as raw:
        api = Api(raw)
        # Use a complete fixed name to exercise the case-insensitive unique key.
        raw.post(
            "/api/auth/register",
            json={"username": "CanonicalUser", "password": "example123"},
        ).raise_for_status()
        raw.post("/api/auth/register", json={"username": "canonicaluser", "password": "another123"})
        conflict = raw.post(
            "/api/auth/register",
            json={"username": "CANONICALUSER", "password": "another123"},
        )
        assert conflict.status_code == 409 and conflict.json()["code"] == "USERNAME_TAKEN"
        login = api.call(
            "POST",
            "auth/login",
            json={"username": "cAnOnIcAlUsEr", "password": "example123"},
        )
        raw.headers["Authorization"] = "Bearer " + login["access_token"]
        kb = api.call("POST", "kbs", 201, json={"name": "时区"})["kb_id"]
        chat_scope = scope(api, kb)
        api.call("POST", "chat-imports", 202, data=dict(kb_id=kb, source_id=chat_scope["source_id"], text=TEXT))
        rows = api.call("GET", "chat-messages", params=dict(kb_id=kb, source_id=chat_scope["source_id"]))
        payload = dict(
            kb_id=kb,
            request_id=str(uuid4()),
            title="时区幂等",
            evidence_ids=[rows[0]["msg_id"]],
            due_at="2099-12-28T18:00:00.123999+08:00",
            remind_at="2099-12-28T17:00:00.987654+08:00",
        )
        original = api.call("POST", "reminders", 201, json=payload)
        # Same instants expressed in UTC and with lower precision that rounds
        # down to the same DATETIME(3) value are the same business request.
        replay = dict(
            payload,
            due_at="2099-12-28T10:00:00.123001Z",
            remind_at="2099-12-28T09:00:00.987999Z",
        )
        assert api.call("POST", "reminders", json=replay) == original


def test_agent_cross_batch_reschedule_and_beijing_display(tmp_path):
    old_text = "2026-12-21 10:00 | 张老师 | 蓝组请在本周五 17:00 前提交项目报告。"
    new_text = "2026-12-22 09:00 | 张老师 | 蓝组报告改到 12 月 28 日 18:00 截止。"
    with TestClient(create_app(settings=settings(tmp_path))) as raw:
        api = Api(raw)
        _, _token = account(api)
        kb = api.call("POST", "kbs", 201, json={"name": "跨批次时区"})["kb_id"]
        chat_scope = scope(api, kb)
        source = chat_scope["source_id"]
        api.call("POST", "chat-imports", 202, data=dict(kb_id=kb, source_id=source, text=old_text))
        rows = api.call("GET", "chat-messages", params=dict(kb_id=kb, source_id=source))
        first = api.call(
            "POST",
            "task-suggestions",
            json=dict(kb_id=kb, source_id=source, msg_ids=[row["msg_id"] for row in rows]),
        )[0]
        assert first["due_at"] == "2026-12-25T17:00:00+08:00"
        reminder = api.call(
            "POST",
            "reminders",
            201,
            json=dict(
                kb_id=kb,
                request_id=str(uuid4()),
                title=first["title"],
                assignee=first["assignee"],
                location=first["location"],
                evidence_ids=first["evidence_ids"],
                due_at="2026-12-25T17:00:00+08:00",
                remind_at="2026-12-25T16:00:00+08:00",
                confirm_past=True,
            ),
        )
        api.call("POST", "chat-imports", 202, data=dict(kb_id=kb, source_id=source, text=new_text))
        rows = api.call("GET", "chat-messages", params=dict(kb_id=kb, source_id=source))
        latest = api.call(
            "POST",
            "task-suggestions",
            json=dict(kb_id=kb, source_id=source, msg_ids=[row["msg_id"] for row in rows]),
        )[0]
        assert latest["due_at"] == "2026-12-28T18:00:00+08:00"
        summary = api.call("POST", "analyze", json=dict(kb_id=kb, source_id=source))
        assert "2026-12-21 10:00" in summary["summary"]
        assert "2026-12-22 09:00" in summary["summary"]
        assert "2026-12-21 02:00" not in summary["summary"]

        report = api.call(
            "POST",
            "reports",
            201,
            json=dict(kb_id=kb, source_id=source, mode="local", topic="周报"),
        )
        markdown = report["markdown"]
        confirmed = markdown.split("## 待核实事项", 1)[0]
        pending = markdown.split("## 待核实事项", 1)[1].split("## 参考来源", 1)[0]
        assert "2026-12-25 17:00" in confirmed
        assert "2026-12-28 18:00" in pending
        assert "2026-12-21 10:00" in markdown
        assert "2026-12-21 02:00" not in markdown

        api.call(
            "PATCH",
            "reminders/" + reminder["reminder_id"],
            json=dict(
                version=1,
                due_at="2026-12-28T18:00:00+08:00",
                remind_at="2026-12-28T17:00:00+08:00",
                confirm_past=True,
            ),
        )
        report2 = api.call(
            "POST",
            "reports",
            201,
            json=dict(kb_id=kb, source_id=source, mode="local", topic="周报"),
        )
        markdown2 = report2["markdown"]
        confirmed2 = markdown2.split("## 待核实事项", 1)[0]
        pending2 = markdown2.split("## 待核实事项", 1)[1].split("## 参考来源", 1)[0]
        assert "2026-12-28 18:00" in confirmed2
        assert "提交项目报告" not in pending2
