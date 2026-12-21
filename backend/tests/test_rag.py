import asyncio
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.contracts import ContractError
from app.rag.qa import local_evidence
from app.rag.real import RealRagService
from app.rag.retrieval.fusion import rrf
from app.rag.retrieval.milvus import MilvusIndex


def test_duplicate_chunk_has_one_combined_score():
    results = rrf(["a", "b"], ["b", "c"])
    assert list(results) == ["b", "a", "c"]
    assert results["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert results["a"] == pytest.approx(1 / 61)
    assert rrf([], []) == {}


def uid():
    return str(uuid4())


@pytest.fixture
def module(monkeypatch):
    scope = {"user_id": uid(), "kb_id": uid()}
    key = dict(scope, doc_id=uid())
    chunk = dict(
        key, chunk_id=uid(), chunk_index=0, source="a.md", page=None, text="地点"
    )
    rag = RealRagService(Mock(), Mock(), Mock(), Mock())
    rag.repo.ready_chunks.return_value = [chunk]
    rag.provider.embed_sync.return_value = [[0.0] * 2048]
    rag.index.upsert.return_value = 1
    rag.index.search.return_value = [(chunk["chunk_id"], key["doc_id"])]
    rag.reranker.score.return_value = [0.5]
    monkeypatch.setattr("app.rag.real.bm25", lambda chunks, q: [chunk["chunk_id"]])
    return rag, scope, key, chunk


def test_write_retry_and_guard(module):
    rag, _, key, c = module
    for invalid in ([], [c, c], [dict(c, user_id=uid())], [dict(c, text=" ")]):
        with pytest.raises(ContractError):
            rag.index_documents(key, invalid)
    rag.provider.embed_sync.assert_not_called()
    assert rag.index_documents(key, [c]) == 1
    rows = rag.index.upsert.call_args.args[0]
    assert set(rows[0]) == {"user_id", "kb_id", "doc_id", "chunk_id", "vector"}
    rag.index.upsert.return_value = 0
    with pytest.raises(ContractError) as err:
        rag.index_documents(key, [c])
    assert err.value.code == "INDEX_UNAVAILABLE"
    rag.provider.embed_sync.return_value = [[0.0]]
    with pytest.raises(ContractError) as err:
        rag.index_documents(key, [c])
    assert err.value.code == "MODEL_UNAVAILABLE"
    assert rag.index.upsert.call_count == 2


def test_scope_and_stale_result(module):
    rag, scope, key, c = module
    hits = rag.retrieve(scope, "地点")
    assert hits[0]["rrf_score"] == pytest.approx(2 / 61)
    assert local_evidence(hits)["sources"][0]["excerpt"] == "地点"
    rag.index.search.assert_called_with(scope, {key["doc_id"]}, [0.0] * 2048)
    rag.index.search.return_value = [(uid(), uid()), (c["chunk_id"], uid())]
    assert rag.retrieve(scope, "地点")[0]["rrf_score"] == pytest.approx(1 / 61)
    rag.repo.ready_chunks.side_effect = [[c], []]
    assert rag.retrieve(scope, "地点") == []


def test_empty_wrong_scope_and_errors(module):
    rag, scope, _, c = module
    rag.repo.ready_chunks.return_value = []
    assert rag.retrieve(scope, "test") == []
    rag.repo.ready_chunks.return_value = [dict(c, kb_id=uid())]
    with pytest.raises(ContractError):
        rag.retrieve(scope, "test")
    rag.provider.embed_sync.assert_not_called()
    rag.repo.ready_chunks.return_value = [c]
    rag.reranker.score.return_value = [0.49]
    assert rag.retrieve(scope, "test") == []
    rag.index.search.side_effect = TimeoutError()
    with pytest.raises(ContractError) as err:
        rag.retrieve(scope, "test")
    assert err.value.code == "INDEX_UNAVAILABLE"


def test_milvus_primary_key_and_filter(module):
    _, scope, key, c = module
    client = Mock()
    index = MilvusIndex(client)
    index.loaded = True
    for field in ("chunk_id", "id"):
        client.search.return_value = [
            [{field: c["chunk_id"], "entity": {"doc_id": key["doc_id"]}}]
        ]
        assert index.search(scope, [key["doc_id"]], [0.0] * 2048) == [
            (c["chunk_id"], key["doc_id"])
        ]
    index.delete(key)
    for method in [client.search, client.delete]:
        assert all(v in method.call_args.kwargs["filter"] for v in key.values())


def test_rewrite_citations_and_refusal(module):
    rag, scope, _, _ = module
    calls = []

    async def stream(prompt):
        calls.append(prompt)
        yield "地点["
        yield "1]见通知[9"
        yield "9]"

    rag.provider.stream = stream

    async def run():
        assert await rag.rewrite("地点", []) == "地点"
        assert "没有找到" in "".join(
            [v async for v in rag.answer_stream("地点", [], local_evidence([]))]
        )
        assert not calls
        history = [
            {"role": role, "content": f"turn{i}"}
            for i in range(4)
            for role in ("user", "assistant")
        ]
        await rag.rewrite("地点", history)
        assert "turn0" not in calls[0] and "turn3" in calls[0]
        evidence = local_evidence(rag.retrieve(scope, "地点"))
        assert (
            "".join([v async for v in rag.answer_stream("地点", [], evidence)])
            == "地点[1]见通知"
        )

    asyncio.run(run())


def test_large_document_batches_and_late_invalid_chunk(module):
    rag, _, key, c = module
    chunks = [dict(c, chunk_id=uid(), chunk_index=i) for i in range(129)]
    rag.provider.embed_sync.side_effect = lambda texts: [[0.0] * 2048] * len(texts)
    rag.index.upsert.side_effect = len
    with pytest.raises(ContractError):
        rag.index_documents(key, [*chunks, dict(c, kb_id=uid())])
    rag.provider.embed_sync.assert_not_called()
    assert rag.index_documents(key, chunks) == 129
    assert [len(call.args[0]) for call in rag.index.upsert.call_args_list] == [128, 1]


def test_recheck_in_place_content_change(module):
    rag, scope, _, chunk = module

    def change_during_rerank(query, texts):
        chunk["text"] = "updated after ranking"
        return [1.0]

    rag.reranker.score.side_effect = change_during_rerank
    assert rag.retrieve(scope, "地点") == []


def test_split_grouped_citations_and_non_numeric_text(module):
    rag, scope, _, _ = module

    async def stream(prompt):
        for part in ["地点[1,", " 99] 时间[77，", "1] [备注", "未完"]:
            yield part

    rag.provider.stream = stream
    evidence = local_evidence(rag.retrieve(scope, "地点"))

    async def run():
        return "".join([s async for s in rag.answer_stream("地点", [], evidence)])

    assert asyncio.run(run()) == "地点[1] 时间[1] [备注未完"


def test_existing_foreign_chunk_cannot_be_overwritten(module):
    _, _, key, c = module
    client = Mock()
    index = MilvusIndex(client)
    index.loaded = True
    client.get.return_value = [dict(c, user_id=uid())]
    with pytest.raises(ValueError, match="another document"):
        index.upsert([dict(key, chunk_id=c["chunk_id"], vector=[0.0] * 2048)])
    client.upsert.assert_not_called()
