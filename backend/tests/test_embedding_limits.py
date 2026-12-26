from threading import Lock
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest

pytest.importorskip("openai")
from openai import RateLimitError
from app.contracts import ContractError
from app.providers import paratera
from app.rag.real import RealRagService
from app.rag.retrieval.milvus import MilvusIndex


def limited(code="rate_limit_exceeded", wait="3"):
    response = httpx.Response(429, request=httpx.Request("POST", "https://example.org"),
                              headers={"retry-after": wait})
    return RateLimitError("private", response=response, body={"code": code})


@pytest.fixture
def provider(monkeypatch):
    p = object.__new__(paratera.Paratera)
    p.encoder = Mock(chunk_size=8)
    p._import_lock = Lock()
    p._next_request = 0
    p._interval = 1.25
    monkeypatch.setattr(paratera, "time", Mock(monotonic=lambda: 100))
    return p


def test_backoff(provider):
    provider.encoder.embed_documents.side_effect = [limited(), [[1]]]
    assert provider.embed_import(["x"]) == [[1]]
    paratera.time.sleep.assert_called_once_with(3)
    assert paratera.retry_seconds({"retry-after-ms": "4500"}, 15) == 4.5
    assert paratera.retry_seconds({}, 15) == 15


@pytest.mark.parametrize("error,count,reason", [
    (limited("insufficient_quota"), 1, "额度不足"),
    (limited(), 5, "限流"),
    (limited(wait="600"), 1, "限流"),
])
def test_stop(provider, error, count, reason):
    provider.encoder.embed_documents.side_effect = error
    with pytest.raises(ContractError) as exc:
        provider.embed_import(["private"])
    assert reason in exc.value.message and "private" not in exc.value.message
    assert provider.encoder.embed_documents.call_count == count


def test_resume_780(provider):
    key = {k: str(uuid4()) for k in ("kb_id", "user_id", "doc_id")}
    chunks = [dict(key, chunk_id=str(uuid4()), text=str(i)) for i in range(780)]
    saved = {}
    client = Mock()
    index = MilvusIndex(client)
    index.loaded = True
    client.get.side_effect = lambda *a, ids, **kw: [saved[i] for i in ids if i in saved]

    def store(*args, data, **kw):
        saved.update((r["chunk_id"], r) for r in data)
        return {"upsert_count": len(data)}

    client.upsert.side_effect = store
    rag = RealRagService(None, index, provider)
    vector = [0.1] * 2048
    provider.encoder.embed_documents.side_effect = [[vector] * 8, limited("insufficient_quota")]
    with pytest.raises(ContractError):
        rag.index_documents(key, chunks)
    assert len(saved) == 8 and not rag.progress

    def resume(texts):
        assert rag.progress[(key["user_id"], key["kb_id"], key["doc_id"])] == (len(saved), 780)
        return [vector] * len(texts)

    provider.encoder.embed_documents.side_effect = resume
    assert rag.index_documents(key, chunks) == len(saved) == 780
    assert provider.encoder.embed_documents.call_args_list[2].args[0][0] == "8"
    assert client.upsert.call_count == 98 and not rag.progress
    saved[chunks[0]["chunk_id"]]["kb_id"] = str(uuid4())
    with pytest.raises(ContractError) as exc:
        rag.index_documents(key, chunks)
    assert exc.value.code == "INDEX_UNAVAILABLE"
