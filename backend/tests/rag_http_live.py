"""Opt-in, billable smoke test of the actual FastAPI application using synthetic data."""

import argparse
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
from uuid import uuid4


def verify(c, client, name):
    def call(method, path, **kwargs):
        response = c.request(method, path, **kwargs)
        assert response.is_success, (path, response.status_code, response.json().get("code"))
        return response.json()["data"]

    user = dict(username="qa" + uuid4().hex[:12], password=uuid4().hex[:16])
    call("POST", "auth/register", json=user)
    token = call("POST", "auth/login", json=user)["access_token"]
    c.headers["Authorization"] = "Bearer " + token
    kb = call("POST", "kbs", json={"name": "联调课程"})["kb_id"]
    assert c.get("kbs").headers["X-RAG-Mode"] == "real"
    c.headers["X-Cloud-Consent"] = "allow"
    source = call("POST", "message-sources", json=dict(kb_id=kb, name="课程群", kind="group"))
    filters = dict(source_id=source["source_id"])
    scope = dict(kb_id=kb, **filters)
    sample = (Path(__file__).resolve().parents[2] / "tests/chat-demo.txt").read_text("utf8")
    doc = call("POST", "chat-imports", data=dict(scope, text=sample))
    saved = call("GET", "documents/" + doc["doc_id"])
    assert saved["status"] == "ready", saved["error_code"]
    rows = call("GET", "chat-messages", params=scope)

    def count():
        return client.query(name, filter=f'kb_id == "{kb}"', output_fields=["count(*)"],
                            consistency_level="Strong", timeout=15)[0]["count(*)"]

    assert len(rows) == 5 and count() == 2
    print("5 messages, 2 vectors", flush=True)
    conversation = call("POST", "chat/conversations", json=dict(kb_id=kb, title="验收"))
    cid = conversation["conversation_id"]

    def ask(question, **options):
        data = dict(kb_id=kb, conversation_id=cid, question=question, mode="local", **options)
        result = c.post("chat/stream", json=data)
        assert result.status_code == 200, result.status_code
        answer, sources, done = "", [], False
        for frame in result.text.strip().split("\n\n"):
            event, raw = frame.splitlines()
            payload = json.loads(raw.removeprefix("data: "))
            assert event != "event: error", payload.get("code")
            if event == "event: delta":
                answer += payload["text"]
            if event == "event: sources":
                sources = payload["sources"]
            if event == "event: done":
                done = True
        print(answer, [s["ref"] for s in sources], flush=True)
        assert done and answer and "模拟回答" not in answer
        return answer, sources

    answer, sources = ask("老师让蓝组交的那个文件，最后什么时候交，交到哪？", filters=filters)
    assert [s["msg_id"] for s in sources] == [rows[i]["msg_id"] for i in (0, 2, 3)]
    assert all(x in answer for x in ("18:00", "学习通", "PDF", "[1]", "[2]", "[3]"))
    context = call("GET", f"chat-messages/{sources[-1]['msg_id']}/context",
                   params=dict(scope, radius=1))
    assert rows[3] in context["messages"]
    assert len(call("GET", f"chat/conversations/{cid}/messages")) == 2
    answer, sources = ask("后来改到几点？", filters=filters)
    assert "18:00" in answer and any(s["msg_id"] == rows[3]["msg_id"] for s in sources)
    _, sources = ask("蓝组报告何时提交？", filters=dict(
        filters, sender="张老师", end_at="2026-12-22T00:00:00+08:00"))
    assert sources and all(s["msg_id"] in {rows[i]["msg_id"] for i in (0, 2)} for s in sources)
    file = call("POST", "documents", data={"kb_id": kb},
                files={"file": ("活动.txt", "机器人比赛签到地点为明理楼308室。".encode())})
    assert call("GET", "documents/" + file["doc_id"])["status"] == "ready"
    assert count() == 3
    answer, sources = ask("机器人比赛签到地点在哪里？")
    assert "308" in answer and sources[0]["doc_id"] == file["doc_id"]
    call("DELETE", "documents/" + file["doc_id"])
    assert count() == 2
    call("DELETE", "kbs/" + kb)
    assert count() == 0
    print("HTTP RAG OK, all vectors removed", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-paid", action="store_true", required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    args = parser.parse_args()
    if not args.env_file.is_file():
        parser.error("请提供本机私有配置文件")
    from dotenv import load_dotenv
    from fastapi.testclient import TestClient
    from pymilvus import MilvusClient

    load_dotenv(args.env_file)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        name = "msks_http_qa_" + uuid4().hex
        os.environ.update(
            APP_MODE="sqlite", RAG_MODE="real", MILVUS_COLLECTION=name,
            DATABASE_URL="sqlite+pysqlite:///" + (root / "qa.db").as_posix(),
            STORAGE_DIR=str(root / "storage"), SESSION_SECRET=secrets.token_hex(32),
        )
        client = MilvusClient(uri=os.getenv("MILVUS_URI", "http://localhost:19530"), timeout=10)
        try:
            if client.has_collection(name):
                raise RuntimeError("集合名冲突")
            try:
                from app.main import app
                with TestClient(app, base_url="http://testserver/api/") as c:
                    verify(c, client, name)
            finally:
                if client.has_collection(name):
                    client.drop_collection(name, timeout=30)
        finally:
            client.close()


if __name__ == "__main__":
    main()
