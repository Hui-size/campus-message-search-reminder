"""Offline lifecycle and HTTP tests. No model weights, network or credentials."""

from dataclasses import replace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.contracts import ContractError
from app.core.settings import Settings
from app.main import create_app
from app.rag import real


def config(tmp_path):
    return Settings.from_env({
        "APP_MODE": "sqlite", "RAG_MODE": "real", "SESSION_SECRET": "a" * 40,
        "DATABASE_URL": "sqlite+pysqlite:///" + (tmp_path / "qa.db").as_posix(),
        "STORAGE_DIR": str(tmp_path / "storage"),
    })


def test_real_requires_explicit_mode_and_persistence(tmp_path):
    assert Settings.from_env({}).rag_mode == "mock"
    with pytest.raises(RuntimeError):
        replace(config(tmp_path), mode="mock")
    with pytest.raises(RuntimeError):
        Settings.from_env({"RAG_MODE": "typo"})


def test_startup_failure_cannot_fall_back(tmp_path, monkeypatch):
    index = Mock()
    index.ensure.side_effect = OSError("private SDK message")
    monkeypatch.setattr(real, "_connect", lambda clients: (index, Mock()))
    with pytest.raises(ContractError) as exc:
        with TestClient(create_app(settings=config(tmp_path))):
            pytest.fail("unavailable index")
    assert exc.value.code == "INDEX_UNAVAILABLE"
    assert "private" not in str(exc.value)
    index.client.close.assert_called_once()


@pytest.fixture
def cloud(tmp_path, monkeypatch):
    index, provider = Mock(), Mock()
    index.upsert.side_effect = lambda rows: len(rows)
    provider.embed_sync.side_effect = lambda texts: [[0.] * 2048 for _ in texts]
    connect = Mock(return_value=(index, provider))
    monkeypatch.setattr(real, "_connect", connect)
    monkeypatch.setattr(real.shared_reranker, "load", lambda: None)
    monkeypatch.setattr(real.shared_reranker, "score", lambda q, texts: [0.9] * len(texts))
    monkeypatch.setattr(real, "bm25", lambda chunks, q, **kw: [c["chunk_id"] for c in chunks])
    index.search.return_value = []
    with TestClient(create_app(settings=config(tmp_path)), base_url="http://test/api/") as c:
        user = dict(username="qa" + uuid4().hex[:12], password="test-12345")
        assert c.post("auth/register", json=user).status_code == 201
        token = c.post("auth/login", json=user).json()["data"]["access_token"]
        c.headers["Authorization"] = "Bearer " + token
        kb = c.post("kbs", json={"name": "云端联调"}).json()["data"]["kb_id"]
        assert c.get("kbs").headers["X-RAG-Mode"] == "real"
        yield c, kb, index, provider
    connect.assert_called_once()
    index.client.close.assert_called_once()


def test_real_chat_scope_time_and_error_stream(cloud):
    c, kb, index, provider = cloud
    group = c.post("message-sources", json=dict(kb_id=kb, name="课程", kind="group"))
    source = group.json()["data"]["source_id"]
    text = "2026-12-22 00:05 | 张老师 | 提交报告\n2026-12-22 00:06 | 学生 | 其他人正文"
    c.post("chat-imports", data=dict(kb_id=kb, source_id=source, text=text))
    assert len(index.upsert.call_args.args[0]) == 1
    conv = c.post("chat/conversations", json=dict(kb_id=kb, title="课程")).json()["data"]
    data = dict(kb_id=kb, conversation_id=conv["conversation_id"], mode="local",
                question="报告", filters=dict(source_id=source, sender="张老师"))
    other = c.post("kbs", json={"name": "另一个库"}).json()["data"]["kb_id"]
    cross = dict(data, kb_id=other)
    del cross["filters"]
    assert c.post("chat/stream", json=cross).status_code == 404
    assert c.post("chat/stream", json=dict(data, mode="hybrid")).status_code == 422
    assert provider.embed_sync.call_count == 1

    async def stream(prompt):
        assert "其他人正文" not in prompt
        assert "2026-12-22T00:05:00+08:00" in prompt
        assert source not in prompt
        yield "提交报告["
        yield "1][99]"

    provider.stream = stream
    response = c.post("chat/stream", json=data).text
    assert "event: done" in response and "[1]" in response and "[99]" not in response
    assert "其他人正文" not in response and "2026-12-21T16:05:00.000Z" in response
    index.search.assert_called_once()
    provider.embed_sync.side_effect = TimeoutError("private payload")
    data["filters"].pop("sender")
    failed = c.post("chat/stream", json=data).text
    assert "MODEL_UNAVAILABLE" in failed and "private payload" not in failed
    assert "event: done" not in failed
    history = c.get(f"chat/conversations/{conv['conversation_id']}/messages")
    assert len(history.json()["data"]) == 2


def test_real_attachment_retry_and_delete(cloud):
    c, kb, index, _ = cloud
    index.upsert.side_effect = [TimeoutError(), 1]
    doc = c.post("documents", data={"kb_id": kb}, files={"file": ("a.txt", b"test")})
    path = "documents/" + doc.json()["data"]["doc_id"]
    assert c.get(path).json()["data"]["error_code"] == "INDEX_UNAVAILABLE"
    assert c.post(path + "/retry").status_code == 202
    assert c.get(path).json()["data"]["status"] == "ready"
    assert index.upsert.call_args_list[0] == index.upsert.call_args_list[1]
    index.delete_kb.side_effect = [TimeoutError(), None]
    assert c.delete("kbs/" + kb).status_code == 503
    assert c.get(path).status_code == 200
    assert c.delete("kbs/" + kb).status_code == 200
    assert index.delete_kb.call_args.args[0]["kb_id"] == kb
