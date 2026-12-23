"""Chat import limits and the local time seen in streamed answers."""

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.main import create_app


@pytest.fixture(params=["mock", "sqlite"])
def chat(request, tmp_path):
    settings = Settings(
        mode=request.param,
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'qa.db').as_posix()}",
        session_secret="test-only-secret-for-chat-boundaries",
        storage_dir=tmp_path / "storage",
        token_ttl_seconds=3600,
    )
    with TestClient(create_app(settings=settings), base_url="http://testserver/api/") as c:
        user = dict(username="qa" + uuid4().hex[:10], password="mock-12345")
        assert c.post("auth/register", json=user).status_code == 201
        token = c.post("auth/login", json=user).json()["data"]["access_token"]
        c.headers["Authorization"] = "Bearer " + token
        kb = c.post("kbs", json={"name": "测试库"}).json()["data"]["kb_id"]
        group = c.post("message-sources", json=dict(kb_id=kb, name="测试群", kind="group"))
        yield c, dict(kb_id=kb, source_id=group.json()["data"]["source_id"])


@pytest.mark.parametrize("kind", ["paste", "file", "urlencoded"])
def test_chat_utf8_limit(chat, kind):
    client, scope = chat
    prefix = "2026-12-22 00:05 | 张老师 | "
    for size in (2**20, 2**21, 2**21 + 1):
        count, extra = divmod(size - len(prefix.encode()), 3)
        text = prefix + "字" * count + "a" * extra
        if kind == "paste":
            result = client.post("chat-imports", data=scope, files={"text": (None, text)})
        elif kind == "file":
            result = client.post("chat-imports", data=scope, files={"file": ("群.txt", text.encode())})
        else:
            result = client.post("chat-imports", data=dict(scope, text=text))
        if size <= 2**21:
            assert result.status_code == 202, result.text[:200]
            doc = result.json()["data"]
            assert client.get("documents/" + doc["doc_id"]).json()["data"]["status"] == "ready"
        else:
            assert result.status_code == 413
            assert result.json()["code"] == "FILE_TOO_LARGE"
    rows = client.get("chat-messages", params=scope).json()["data"]
    assert len(rows) == 2


def test_stream_uses_beijing_time_across_midnight(chat):
    client, scope = chat
    text = "2026-12-22 00:05 | 张老师 | 请提交项目报告。"
    assert client.post("chat-imports", data=dict(scope, text=text)).status_code == 202
    kb = scope["kb_id"]
    conv = client.post("chat/conversations", json=dict(kb_id=kb, title="问答"))
    payload = dict(
        kb_id=kb, conversation_id=conv.json()["data"]["conversation_id"],
        mode="local", question="项目报告", filters={"source_id": scope["source_id"]},
    )
    stream = client.post("chat/stream", json=payload)
    assert stream.status_code == 200
    frames = [frame.splitlines() for frame in stream.text.strip().split("\n\n")]
    assert frames[-1][0] == "event: done"
    answer = "".join(json.loads(data[6:])["text"] for name, data in frames if name == "event: delta")
    assert "2026-12-22 00:05 张老师" in answer
    original = client.get("chat-messages", params=scope).json()["data"][0]
    assert json.loads(frames[-2][1][6:])["sources"][0]["sent_at"] == original["sent_at"]
