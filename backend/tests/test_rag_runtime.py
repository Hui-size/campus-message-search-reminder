"""Offline lifecycle and HTTP tests. No model weights, network or credentials."""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.contracts import ContractError
from app.core.settings import Settings
from app.core.timefmt import BEIJING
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
        denied = c.post("analyze", json={})
        assert denied.status_code == 403 and denied.json()["code"] == "CLOUD_CONSENT_REQUIRED"
        c.headers["X-Cloud-Consent"] = "allow"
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


def test_sender_overview_calendar_year(cloud):
    c, kb, index, provider = cloud
    source = c.post("message-sources", json=dict(kb_id=kb, name="课程", kind="group")).json()["data"]["source_id"]
    text = "\n".join([
        "2016-12-31 23:59 | 唐宁 | 前一年",
        "2017-01-01 00:00 | 唐宁 | 元旦安排",
        "2017-01-01 00:01 | 李明 | 其他人正文",
        "2017-12-31 23:59 | 唐宁 | 年末通知",
        "2018-01-01 00:00 | 唐宁 | 下一年",
    ])
    c.post("chat-imports", data=dict(kb_id=kb, source_id=source, text=text))
    conv = c.post("chat/conversations", json=dict(kb_id=kb, title="课程")).json()["data"]

    def ask(question, **filters):
        data = dict(kb_id=kb, conversation_id=conv["conversation_id"], mode="local",
                    question=question, filters=dict(source_id=source, **filters))
        result = c.post("chat/stream", json=data).text
        assert "event: done" in result
        return result

    for question in ("我想知道2017年的发送的信息", "2017年有哪些消息？", "查看2017年的聊天记录"):
        overview = ask(question)
        assert "共有 3 条消息" in overview and "2 位发送人" in overview
        assert all(item in overview for item in ("元旦安排", "其他人正文", "年末通知"))
        assert "前一年" not in overview and "下一年" not in overview
    assert "共有 2 条消息" in ask("请帮我查找2017年1月1日的消息")
    assert "共有 1 条消息" in ask("2017年12月的消息")
    assert "日期无效" in ask("2017年2月29日的消息")
    assert "没有该时段的消息" in ask("2019年发的消息")
    assert "唐宁共发了 2 条" in ask("我想知道2017年唐宁发送的信息")
    answer = ask("2017年唐宁说了什么内容")
    assert "唐宁共发了 2 条" in answer and "元旦安排" in answer and "年末通知" in answer
    assert not any(t in answer for t in ("前一年", "下一年", "其他人正文"))
    partial = ask("唐宁在2017年说了什么？", start_at="2017-02-01T00:00:00+08:00")
    assert "年末通知" in partial and "元旦安排" not in partial
    assert "没有交集" in ask("2017年唐宁说了什么", end_at="2017-01-01T00:00:00+08:00")
    assert "没有找到" in ask("2017年唐宁说了什么", sender="李明")
    index.search.assert_not_called()


def test_multiple_sources_and_delete_history(cloud):
    c, kb, index, provider = cloud
    ids = []
    for label in ["甲", "乙", "丙"]:
        group = c.post("message-sources", json=dict(kb_id=kb, name=label, kind="group"))
        sid = group.json()["data"]["source_id"]
        ids.append(sid)
        c.post("chat-imports", data=dict(kb_id=kb, source_id=sid,
               text=f"2017-01-01 08:00 | 唐宁 | {label}组提交报告"))
    cid = c.post("chat/conversations", json=dict(kb_id=kb, title="测试")).json()["data"]["conversation_id"]
    filters = dict(source_id=ids[0], additional_source_ids=[ids[1]])
    data = dict(kb_id=kb, conversation_id=cid, mode="local", question="2017年唐宁说了什么", filters=filters)
    text = c.post("chat/stream", json=data).text
    assert "共发了 2 条" in text and "甲组" in text and "乙组" in text and "丙组" not in text
    for extra, status in [([str(uuid4())], 404), ([ids[0]], 422)]:
        bad = dict(data, filters=dict(filters, additional_source_ids=extra))
        assert c.post("chat/stream", json=bad).status_code == status

    async def stream(prompt):
        assert "甲组" in prompt and "乙组" in prompt and "丙组" not in prompt
        yield "测试[1][2]"

    provider.stream = stream
    provider.embed_sync.reset_mock()
    result = c.post("chat/stream", json=dict(data, question="提交报告")).text
    assert "event: done" in result and "丙组" not in result
    assert provider.embed_sync.call_count == 1
    path = "chat/conversations/" + cid
    assert len(c.get(path + "/messages").json()["data"]) == 4
    owner = c.headers["Authorization"]
    other = dict(username="u" + uuid4().hex[:12], password="other-45678")
    c.post("auth/register", json=other)
    token = c.post("auth/login", json=other).json()["data"]["access_token"]
    assert c.delete(path, headers={"Authorization": "Bearer " + token}).status_code == 404
    assert c.headers["Authorization"] == owner
    assert c.delete(path).status_code == 200
    assert c.get(path + "/messages").status_code == 404
    assert c.delete(path).status_code == 404
    assert len(c.get("chat-messages", params=dict(kb_id=kb, source_id=ids[0])).json()["data"]) == 1


def test_import_progress_visible_only_while_indexing(cloud):
    c, kb, index, provider = cloud
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    entered, finish = Event(), Event()

    def pause(texts):
        entered.set()
        assert finish.wait(timeout=15)
        return [[0.] * 2048 for _ in texts]

    provider.embed_sync.side_effect = pause
    with ThreadPoolExecutor(max_workers=1) as pool:
        request = pool.submit(c.post, "documents", data={"kb_id": kb},
                              files={"file": ("a.txt", b"test")})
        try:
            assert entered.wait(timeout=10)
            rows = c.get("documents", params={"kb_id": kb}).json()["data"]
            path = "documents/" + rows[0]["doc_id"]
            current = c.get(path).json()["data"]
            assert current["status"] == "indexing"
            assert current["index_progress"] == {"completed": 0, "total": 1}
        finally:
            finish.set()
        assert request.result().status_code == 202
    ready = c.get(path).json()["data"]
    assert ready["status"] == "ready" and "index_progress" not in ready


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


def test_cloud_revocation_stops_all_model_routes(cloud):
    c, _, index, provider = cloud
    before = list(index.mock_calls)
    del c.headers["X-Cloud-Consent"]
    for path in ("documents", "documents/example/retry", "chat/stream", "analyze",
                 "reports", "chat-imports", "task-suggestions"):
        response = c.post(path)
        assert response.status_code == 403, path
        assert response.json()["code"] == "CLOUD_CONSENT_REQUIRED"
        assert response.json()["message"] == "请先授权智能处理"
    assert not provider.mock_calls and index.mock_calls == before


def test_assistant_scope_dates_fallback_and_tools(cloud):
    c, kb, index, provider = cloud
    group = c.post("message-sources", json=dict(kb_id=kb, name="课程", kind="group"))
    source = group.json()["data"]["source_id"]
    today = datetime.now(BEIJING).date()
    yesterday = today - timedelta(days=1)
    text = (
        f"{yesterday} 10:00 | 张老师 | 蓝组请在 {today:%Y年%m月%d日} 17:00 前提交项目报告到学习通。\n"
        f"{today} 00:01 | 李老师 | 红组请在明天 12:00 前报名答辩。"
    )
    assert c.post("chat-imports", data=dict(kb_id=kb, source_id=source, text=text)).is_success
    conv = c.post("chat/conversations", json=dict(kb_id=kb, title="群聊")).json()["data"]
    data = dict(kb_id=kb, conversation_id=conv["conversation_id"], mode="local",
                filters=dict(source_id=source))

    def ask(question):
        response = c.post("chat/stream", json=dict(data, question=question))
        assert "event: done" in response.text, response.text
        return response.text

    prompts = []

    async def invalid(prompt):
        prompts.append(prompt)
        yield "invalid JSON"

    provider.stream = invalid
    assert "多位老师" in ask("老师有哪些任务？")
    assert not prompts
    response = ask("昨天张老师有哪些任务？")
    assert "本地规则" in response and "提交项目报告" in response
    assert "报名答辩" not in response and "报名答辩" not in prompts[-1]
    assert "event: tools" in response
    assert "提交项目报告" in ask("昨天老师有哪些任务？")
    response = ask("今天要交什么？")
    tools = json.loads(response.split("event: tools\ndata: ")[1].splitlines()[0])
    assert len(tools["rows"]) == len(tools["suggestions"]) == 1
    assert tools["rows"][0]["sender"] == "张老师"
    assert "报名答辩" in ask("今天群里说了什么？")
    assert c.get("reminders", params={"kb_id": kb}).json()["data"] == []
    index.search.assert_not_called()
