from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import inbox
from app.main import app

TEXT = (
    (Path(__file__).resolve().parents[2] / "tests/chat-demo.txt")
    .read_text(encoding="utf8")
    .strip()
)


def account():
    client = TestClient(app, base_url="http://testserver/api/")
    credentials = {"username": "qa" + uuid4().hex[:12], "password": "mock-12345"}
    assert client.post("auth/register", json=credentials).status_code == 201
    token = client.post("auth/login", json=credentials).json()["data"]["access_token"]
    client.headers["Authorization"] = "Bearer " + token
    kb = client.post("kbs", json={"name": "课程"}).json()["data"]["kb_id"]
    return client, kb


def source(client, kb):
    result = client.post(
        "message-sources", json={"kb_id": kb, "name": "课程群", "kind": "group"}
    )
    assert result.status_code == 201
    return {"kb_id": kb, "source_id": result.json()["data"]["source_id"]}


@pytest.fixture
def batch():
    client, kb = account()
    scope = source(client, kb)
    response = client.post("chat-imports", data=dict(scope, text=TEXT))
    assert response.status_code == 202, response.text
    doc = response.json()["data"]
    assert doc["status"] == "pending"
    assert client.get("documents/" + doc["doc_id"]).json()["data"]["status"] == "ready"
    rows = client.get("chat-messages", params=scope).json()["data"]
    assert len(rows) == 5
    return client, scope, rows, doc["doc_id"]


def test_import(batch):
    c, s, rows, _ = batch
    file = {"file": ("群聊.txt", TEXT.replace("\n", "\r\n").encode("utf-8-sig"))}
    assert c.post("chat-imports", data=s, files=file).status_code == 409
    assert (
        c.post("chat-imports", data=source(c, s["kb_id"]), files=file).status_code
        == 202
    )
    assert (
        c.post("chat-imports", data=dict(s, text=TEXT), files=file).status_code == 422
    )
    assert (
        c.post("chat-imports", data=s, files={"file": ("x.txt", b"\xff")}).status_code
        == 422
    )
    bad = c.post(
        "chat-imports", data=dict(s, text=TEXT + "\n2026-02-30 10:00 | 李 | test")
    )
    assert bad.status_code == 422 and "第 6 行" in bad.json()["message"]
    assert c.get("chat-messages", params=s).json()["data"] == rows
    assert (
        c.post(
            "chat-imports", data=dict(s, text="2026-12-23 09:00 | 李 | a|b\n补充")
        ).status_code
        == 202
    )
    assert c.get("chat-messages", params=s).json()["data"][-1]["body"] == "a|b\n补充"
    assert (
        c.post("documents", data={"kb_id": s["kb_id"]}, files=file).status_code == 202
    )


def test_scope(batch):
    c, s, rows, _ = batch
    other, _ = account()
    assert other.get("chat-messages", params=s).status_code == 404
    window = dict(
        s,
        sender="张老师",
        start_at="2026-12-21T10:00:00+08:00",
        end_at="2026-12-22T09:00:00+08:00",
    )
    assert c.get("chat-messages", params=window).json()["data"] == [rows[0], rows[2]]
    path = "chat-messages/" + rows[3]["msg_id"] + "/context"
    assert c.get(path, params=dict(s, radius=1)).json()["data"]["messages"] == rows[2:]
    assert c.get(path, params=dict(s, radius=11)).status_code == 422
    assert c.get(path, params=source(c, s["kb_id"])).status_code == 404
    assert other.get(path, params=s).status_code == 404
    assert (
        c.get("chat/conversations", params={"kb_id": s["kb_id"]}).json()["data"] == []
    )


def test_confirmation(batch, monkeypatch):
    c, s, rows, doc = batch
    kb = {"kb_id": s["kb_id"]}

    def at(hour):
        monkeypatch.setattr(
            inbox, "clock", lambda: datetime(2026, 12, 28, hour, tzinfo=UTC)
        )

    at(8)
    ids = [r["msg_id"] for r in rows]
    assert (
        c.post("task-suggestions", json=dict(s, msg_ids=ids[-1:])).json()["data"] == []
    )
    draft = c.post("task-suggestions", json=dict(s, msg_ids=ids)).json()["data"][0]
    assert draft["needs_review"]
    assert draft["due_at"] == "2026-12-28T18:00:00+08:00"
    assert c.get("reminders", params=kb).json()["data"] == []
    payload = dict(
        kb,
        request_id=str(uuid4()),
        title="蓝组报告",
        evidence_ids=ids,
        due_at="2026-12-28T18:00:00+08:00",
        remind_at="2026-12-28T17:00:00+08:00",
    )
    assert (
        c.post(
            "reminders", json=dict(payload, remind_at="2026-12-28T19:00:00+08:00")
        ).status_code
        == 422
    )
    assert c.post("reminders", json=payload).status_code == 201
    retry = c.post("reminders", json=payload)
    assert retry.status_code == 200
    assert c.post("reminders", json=dict(payload, title="其他")).status_code == 409
    path = "reminders/" + retry.json()["data"]["reminder_id"]
    other, other_kb = account()
    assert (
        other.patch(path, json={"version": 1, "status": "completed"}).status_code == 404
    )
    assert (
        other.post("reminders", json=dict(payload, kb_id=other_kb)).status_code == 404
    )

    def due():
        return c.get("reminders", params=dict(kb, view="due")).json()["data"]

    assert due() == []
    at(9)
    assert len(due()) == 1 and not due()[0]["overdue"]
    assert c.patch(path, json={"version": 1, "read": True}).json()["data"]["read_at"]
    assert c.patch(path, json={"version": 1, "status": "completed"}).status_code == 409
    at(10)
    assert not due()[0]["overdue"]
    at(11)
    assert due()[0]["overdue"] and due()[0]["read_at"]
    changed = c.patch(
        path,
        json={
            "version": 2,
            "due_at": "2026-12-29T10:00:00+08:00",
            "remind_at": "2026-12-29T09:00:00+08:00",
        },
    )
    assert changed.json()["data"]["read_at"] is None and not due()
    assert c.delete("documents/" + doc).status_code == 200
    assert (
        c.post("reminders", json=dict(payload, request_id=str(uuid4()))).status_code
        == 409
    )
    assert c.get("chat-messages", params=s).json()["data"] == []
    assert c.get("reminders", params=kb).json()["data"][0]["source_missing"]
    assert (
        c.patch(path, json={"version": 3, "status": "cancelled"}).json()["data"][
            "status"
        ]
        == "cancelled"
    )
    assert c.delete("kbs/" + s["kb_id"]).status_code == 200
    assert c.get("reminders", params=kb).status_code == 404


def test_retry_after_chat_index_failure(monkeypatch):
    from app.contracts import ContractError
    from app.rag.qa import RagService

    c, kb = account()
    scope = source(c, kb)
    calls = []
    original = RagService.index_documents

    def fail_once(self, key, chunks):
        calls.append([chunk["chunk_id"] for chunk in chunks])
        if len(calls) == 1:
            raise ContractError("INDEX_UNAVAILABLE", "联调索引不可用")
        return original(self, key, chunks)

    monkeypatch.setattr(RagService, "index_documents", fail_once)
    result = c.post("chat-imports", data=dict(scope, text=TEXT))
    assert result.status_code == 202
    path = "documents/" + result.json()["data"]["doc_id"]
    failed = c.get(path).json()["data"]
    assert failed["status"] == "failed" and failed["error_code"] == "INDEX_UNAVAILABLE"
    assert not c.get("chat-messages", params=scope).json()["data"]
    assert c.post(path + "/retry").status_code == 202
    ready = c.get(path).json()["data"]
    assert ready["status"] == "ready" and ready["error_code"] is None
    assert len(calls) == 2 and calls[0] == calls[1]
    assert len(c.get("chat-messages", params=scope).json()["data"]) == 5
    assert c.post(path + "/retry").status_code == 409