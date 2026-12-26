"""Offline checks for scoped hybrid retrieval, including adversarial repository results."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.contracts import ContractError
from app.core.config import uid
from app.main import app
from app.rag.qa import local_evidence, sender_overview
from app.rag.real import RealRagService
from app.rag.retrieval.milvus import MilvusIndex
from app.services.workspace import Workspace

SAMPLE = (Path(__file__).parents[2] / "tests/chat-demo.txt").read_text("utf8").strip()


@pytest.fixture
def data():
    w = Workspace("test")
    kb = uid()
    w.repo.kbs[kb] = {}
    scope = w.repo.scope(kb)

    def group():
        return {
            "source_id": w.inbox.create(kb, "课程群", "group", "Asia/Shanghai")[
                "source_id"
            ]
        }

    a, b = group(), group()
    w.import_chat(kb, a["source_id"], SAMPLE)
    w.import_chat(kb, b["source_id"], "2026-12-21 10:00 | 张老师 | 蓝组报告提交到北楼")
    return w, scope, a, b


def real(w):
    service = RealRagService(w.repo, Mock(), Mock(), Mock(), reader=w.inbox)
    service.provider.embed_sync.return_value = [[0.0] * 2048]
    service.index.search.side_effect = lambda *args, allowed: list(allowed.items())
    service.reranker.score.side_effect = lambda q, texts: [0.99] * len(texts)
    return service


def test_both_retrievers_use_only_matching_rows(data, monkeypatch):
    w, scope, a, b = data
    filters = dict(
        a,
        sender="张老师",
        start_at="2026-12-21T02:00:00Z",
        end_at="2026-12-22T01:00:00Z",
    )
    spy = Mock(return_value=[])
    monkeypatch.setattr("app.rag.real.bm25", spy)
    rag = real(w)
    hits = rag.retrieve(scope, "蓝组提交报告", filters=filters)
    expected = w.inbox.candidates(scope, filters)
    assert len(expected) == 2
    first, second = [c for c, _ in expected]
    assert first["chunk_id"] == second["chunk_id"]
    assert spy.call_args.args[0] == [
        dict(first, text=first["text"] + "\n" + second["text"])
    ]
    assert rag.reranker.score.call_args.args[1] == [first["text"], second["text"]]
    assert rag.index.search.call_args.kwargs["allowed"] == {
        c["chunk_id"]: c["doc_id"] for c, _ in expected
    }
    assert [h["chat"]["msg_id"] for h in hits] == [s["msg_id"] for _, s in expected]
    assert local_evidence(hits, filters)["warnings"]
    assert all(h["chat"]["source_id"] != b["source_id"] for h in hits)


def test_shared_block_has_distinct_message_scores(data):
    w, scope, a, _ = data
    rows = w.inbox.select(scope, a)
    blocks = w.inbox.batch_chunks(w.repo.key(rows[0]["doc_id"]))
    assert [b["text"] for b in blocks] == [
        "\n".join(r["body"] for r in part) for part in (rows[:3], rows[3:])
    ]
    assert [w.inbox.links[r["msg_id"]][0]["position"] for r in rows] == [0, 1, 2, 0, 1]
    rag = real(w)
    rag.reranker.score.side_effect = lambda q, texts: [
        0.9 if "学习通" in t else 0.1 for t in texts
    ]
    for engine in (w.rag, rag):
        hits = engine.retrieve(scope, "学习通", 10, filters=a)
        assert [hit["chat"]["msg_id"] for hit in hits] == [rows[2]["msg_id"]]
        assert hits[0]["chunk"]["chunk_id"] == blocks[0]["chunk_id"]
        assert hits[0]["chat"]["excerpt"] == rows[2]["body"]


def test_mixed_chunk_redacts_before_scoring(data, monkeypatch):
    w, scope, a, _ = data
    pairs = w.inbox.candidates(scope, a)
    c, s = pairs[0]
    combined = dict(c, text=c["text"] + "\n绝密其他发送人")
    other = dict(pairs[1][1], chunk_id=c["chunk_id"])
    monkeypatch.setattr(
        w.inbox,
        "candidates",
        lambda *_: [(combined, dict(s, excerpt=combined["text"])), (combined, other)],
    )
    spy = Mock(return_value=[c["chunk_id"]])
    monkeypatch.setattr("app.rag.real.bm25", spy)
    rag = real(w)
    hits = rag.retrieve(scope, "报告", filters=dict(a, sender="张老师"))
    assert spy.call_args.args[0][0]["text"] == c["text"]
    assert rag.reranker.score.call_args.args[1] == [c["text"]]
    assert hits[0]["chat"]["excerpt"] == c["text"]


def test_rerank_concurrent_delete_discards_evidence(data, monkeypatch):
    w, scope, a, _ = data
    rag = real(w)
    monkeypatch.setattr("app.rag.real.bm25", lambda *args, **kwargs: [])

    def delete(_, texts):
        w.remove(w.inbox.select(scope, a)[0]["doc_id"])
        return [0.9] * len(texts)

    rag.reranker.score.side_effect = delete
    assert rag.retrieve(scope, "报告", filters=a) == []


def test_empty_unauthorized_and_invalid_ranges(data):
    w, scope, a, _ = data
    rag = real(w)
    assert rag.retrieve(scope, "报告", filters=dict(a, sender="无")) == []
    for f in [
        dict(a, start_at="2026-12-21"),
        dict(a, start_at="2026-12-21T00:00:00Z", end_at="2026-12-21T00:00:00Z"),
        {"source_id": uid()},
    ]:
        with pytest.raises(ContractError):
            rag.retrieve(scope, "报告", filters=f)
    with pytest.raises(ContractError):
        rag.retrieve(dict(scope, user_id=uid()), "报告", filters=a)
    rag.index.search.assert_not_called()
    rag.provider.embed_sync.assert_not_called()


def test_milvus_batches_keep_global_nearest():
    index = MilvusIndex(Mock())
    index.loaded = True
    scope = {"user_id": uid(), "kb_id": uid()}
    doc = uid()
    ids = sorted(uid() for _ in range(257))

    def response(i, distance):
        return [[{"id": ids[i], "entity": {"doc_id": doc}, "distance": distance}]]

    index.client.search.side_effect = [response(0, 2), response(-1, 1)]
    assert index.search(scope, {doc}, [], allowed=dict.fromkeys(ids, doc)) == [
        (ids[-1], doc),
        (ids[0], doc),
    ]
    first, last = [call.kwargs["filter"] for call in index.client.search.call_args_list]
    assert ids[-1] not in first and ids[-1] in last and ids[0] not in last
    assert all(
        scope["user_id"] in s and scope["kb_id"] in s and doc in s
        for s in (first, last)
    )


def test_sender_overview_uses_only_scoped_original_messages(data):
    w, scope, group, _ = data
    text, sources = sender_overview(w.inbox, scope, group, "老师")
    assert [item["ref"] for item in sources] == [1, 2, 3]
    assert all(item["sender"] == "张老师" for item in sources)
    assert "学习通" in text and "北楼" not in text and "收到" not in text
    window = dict(group, end_at="2026-12-22T00:00:00+08:00")
    text, sources = sender_overview(w.inbox, scope, window, "张老师")
    assert len(sources) == 2 and "28 日" not in text
    assert not sender_overview(w.inbox, scope, dict(group, sender="林同学"), "老师")[1]


def test_sender_overview_asks_for_sender_and_counts_long_messages_once(data):
    w, scope, group, _ = data
    w.import_chat(
        scope["kb_id"], group["source_id"], "2026-12-23 09:00 | 李老师 | " + "甲" * 501
    )
    text, sources = sender_overview(w.inbox, scope, group, "老师")
    assert "多位老师" in text and not sources
    text, sources = sender_overview(w.inbox, scope, group, "李老师")
    assert len(sources) == 1 and "共发了 1 条" in text


def test_amendments_and_ambiguity(data):
    w, scope, a, _ = data
    w.import_chat(
        scope["kb_id"],
        a["source_id"],
        "2026-12-23 09:00 | 张老师 | 蓝组报告延期，具体日期待定。\n2026-12-24 09:00 | 张老师 | 红组报告改到明天。",
    )
    hits = w.rag.retrieve(scope, "蓝组报告", filters=a)
    assert [h["chat"]["ref"] for h in hits] == [1, 2, 3]
    assert [h["chat"]["sent_at"][:10] for h in hits] == [
        "2026-12-21",
        "2026-12-22",
        "2026-12-23",
    ]
    assert local_evidence(hits, a)["warnings"]
    assert not w.rag.retrieve(scope, "火星卫星", filters=a)


def test_history_scoped_to_same_source_and_window(monkeypatch):
    client = TestClient(app, base_url="http://testserver/api/")
    user = {"username": uid(), "password": "mock-12345"}
    client.post("auth/register", json=user)
    client.headers["Authorization"] = (
        "Bearer " + client.post("auth/login", json=user).json()["data"]["access_token"]
    )
    kb = client.post("kbs", json={"name": "test"}).json()["data"]["kb_id"]
    source = client.post(
        "message-sources", json={"kb_id": kb, "name": "课程", "kind": "group"}
    ).json()["data"]["source_id"]
    client.post("chat-imports", data={"kb_id": kb, "source_id": source, "text": SAMPLE})
    cid = client.post("chat/conversations", json={"kb_id": kb, "title": "qa"}).json()[
        "data"
    ]["conversation_id"]
    from app.rag.qa import RagService

    captured = []
    rewrite = RagService.rewrite

    async def record(self, q, history):
        captured.append(history)
        return await rewrite(self, q, history)

    monkeypatch.setattr(RagService, "rewrite", record)

    def ask(question, **kwargs):
        r = client.post(
            "chat/stream",
            json=dict(
                kb_id=kb, conversation_id=cid, question=question, mode="local", **kwargs
            ),
        )
        assert "event: done" in r.text
        return r.text

    f = {"source_id": source}
    ask("蓝组报告交什么", filters=f)
    assert "28 日" in ask("后来改到几点？", filters=f)
    assert len(captured[-1]) == 2
    assert "28 日" not in ask(
        "蓝组报告", filters=dict(f, end_at="2026-12-22T00:00:00+08:00")
    )
    assert not captured[-1]
    ask("后来改到几点？")
    assert not captured[-1]
    previous_calls = len(captured)
    for question in ("老师发了哪些内容？", "张老师最近都发了哪些通知？"):
        result = ask(question, filters=f)
        assert "张老师共发了 3 条消息" in result and "学习通" in result
        assert "林同学" not in result
    assert len(captured) == previous_calls


def test_index_retry_reuses_ids_and_hides_failed_batch(monkeypatch):
    w = Workspace("test")
    kb = uid()
    w.repo.kbs[kb] = {}
    scope = w.repo.scope(kb)
    source = w.inbox.create(kb, "课程群", "group", "Asia/Shanghai")["source_id"]
    write = Mock(side_effect=[ContractError("INDEX_UNAVAILABLE", "写入失败"), 2])
    monkeypatch.setattr(w.rag, "index_documents", write)
    with pytest.raises(ContractError):
        w.import_chat(kb, source, SAMPLE)
    doc = next(iter(w.repo.docs.values()))
    assert doc["status"] == "failed" and not w.inbox.select(
        scope, {"source_id": source}
    )
    w.index_chat(doc["doc_id"])
    assert doc["status"] == "ready"
    assert write.call_args_list[0] == write.call_args_list[1]
    assert len(w.inbox.select(scope, {"source_id": source})) == 5


def test_scoped_followup_evidence(data):
    w, scope, a, _ = data
    w.import_chat(
        scope["kb_id"],
        a["source_id"],
        """2026-12-22 09:02 | 张老师 | 黄组不变，今天交到邮箱。
2026-12-23 10:00 | 张老师 | 运动会改到操场。
2026-12-24 10:00 | 张老师 | 蓝组请提交修订版。
2026-12-24 10:01 | 小王 | 文件名有要求吗？
2026-12-24 10:03 | 张老师 | 以学号命名，封面不用换。""",
    )

    def answer(q):
        return " ".join(
            h["chat"]["excerpt"] for h in w.rag.retrieve(scope, q, 7, filters=a)
        )

    text = answer("蓝组的修订版怎么命名，封面要换吗")
    assert "学号" in text and "操场" not in text
    text = answer("黄组的报告也跟着蓝组延期了吗")
    assert "黄组不变" in text and "改到 12" in text
    text = answer("蓝组报告截止日期和格式是什么")
    assert "PDF" in text and "操场" not in text and "黄组" not in text


def test_recover_exact_reference_when_sparse_and_dense_miss(data, monkeypatch):
    w, scope, a, _ = data
    w.import_chat(
        scope["kb_id"],
        a["source_id"],
        "2026-12-26 10:11 | 小安 | 检修记录编号为AX-8872，设备已归还",
    )
    rag = real(w)
    monkeypatch.setattr("app.rag.real.bm25", lambda *args, **kwargs: [])
    rag.index.search.side_effect = lambda *args, **kwargs: []
    hits = rag.retrieve(scope, "ax-8872处理好了吗", filters=a)
    assert len(hits) == 1 and "已归还" in hits[0]["chat"]["excerpt"]
    assert not rag.retrieve(
        scope, "ax-8872处理好了吗", filters=dict(a, sender="张老师")
    )
    rag.reranker.score.assert_not_called()
