"""Verify by ID, including same-name groups, foreign owners and re-import."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.contracts import ContractError
from app.main import create_app
from app.rag.indexing import MockIndex
from test_persistent import Api, account, settings


@pytest.mark.parametrize("mode", ["mock", "sqlite"])
def test_source_lifecycle(tmp_path, mode, monkeypatch):
    app = create_app("mock") if mode == "mock" else create_app(settings=settings(tmp_path))
    with TestClient(app) as client:
        api = Api(client)
        _, token = account(api)
        call = api.call
        kb, other = [call("POST", "kbs", 201, json={"name": name})["kb_id"]
                     for name in ("甲", "乙")]
        a, b, c = [
            call("POST", "message-sources", 201,
                 json=dict(kb_id=k, name="同名", kind=kind))["source_id"]
            for k, kind in [(kb, "group"), (kb, "group"), (other, "direct")]
        ]

        def add(k, s, msg="测试通知"):
            return call("POST", "chat-imports", 202, data=dict(
                kb_id=k, source_id=s, text="2026-12-25 10:00 | 张老师 | " + msg
            ))["doc_id"]

        def rows(k, s):
            return call("GET", "chat-messages", params=dict(kb_id=k, source_id=s))

        def groups(k):
            return {g["source_id"]: g for g in call("GET", "message-sources", params=dict(kb_id=k))}

        docs = [add(kb, a), add(kb, a, "另一个批次" * 120)]
        add(kb, b)
        add(other, c)
        attachment = call("POST", "documents", 202, data={"kb_id": kb},
                          files={"file": ("普通附件.txt", b"keep")})["doc_id"]
        controls = rows(kb, b), rows(other, c), groups(kb)[b], groups(other)[c]
        original = rows(kb, a)
        call("POST", "reminders", 201, json=dict(
            kb_id=kb, request_id=str(uuid4()), title="保留待办", assignee="", location="",
            evidence_ids=[original[0]["msg_id"]], due_at="2099-12-28T18:00:00+08:00",
            remind_at="2099-12-28T17:00:00+08:00",
        ))
        path = "message-sources/" + a
        query = "?kb_id=" + kb
        clear = path + "/messages" + query
        for invalid in ["   ", "名" * 81]:
            call("PATCH", path + query, 422, json={"name": invalid})
        call("DELETE", path + "?kb_id=" + other, 404)
        call("DELETE", path + "/messages?kb_id=" + other, 404)
        account(api, "foreign")
        call("DELETE", path + query, 404)
        call("DELETE", clear, 404)
        call("PATCH", path + query, 404, json={"name": "越权"})
        client.headers["Authorization"] = "Bearer " + token
        assert groups(kb)[a]["name"] == "同名"
        call("PATCH", path + query, json={"name": "  更名  "})
        assert groups(kb)[a]["name"] == "更名"
        assert rows(kb, a) == original
        for doc in docs:
            assert call("GET", "documents/" + doc)["filename"] == "聊天记录 · 更名.txt"

        def fail(self, key):
            raise ContractError("INDEX_UNAVAILABLE", "模拟故障")

        with monkeypatch.context() as patch:
            patch.setattr(MockIndex, "delete_document", fail)
            call("DELETE", path + query, 503)
        assert rows(kb, a) == original
        call("DELETE", clear)
        assert rows(kb, a) == [] and groups(kb)[a]["doc_ids"] == []
        assert call("GET", "reminders?kb_id=" + kb)[0]["source_missing"]
        for doc in docs:
            call("GET", "documents/" + doc, 404)
        assert controls == (rows(kb, b), rows(other, c), groups(kb)[b], groups(other)[c])
        add(kb, a)
        call("DELETE", path + query)
        call("DELETE", path + query, 404)
        assert a not in groups(kb)
        assert controls == (rows(kb, b), rows(other, c), groups(kb)[b], groups(other)[c])
        assert call("GET", "documents/" + attachment)["status"] == "ready"
