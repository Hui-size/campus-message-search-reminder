"""Cross-module checks for the v2 team handoff."""

from inspect import signature
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from app.agent.workflow import AgentService
from app.contracts import RAG, Agent, ChatReader, ContractError
from app.core.config import SPEC
from app.rag.qa import RagService
from app.rag.real import RealRagService
from app.services.inbox import Inbox
from app.services.workspace import Workspace


@pytest.mark.parametrize(
    "protocol,service",
    [
        (ChatReader, Inbox),
        (RAG, RagService),
        (RAG, RealRagService),
        (Agent, AgentService),
    ],
)
def test_signature(protocol, service):
    for key, method in vars(protocol).items():
        if key.startswith("_") or not callable(method):
            continue

        def args(fn):
            return [
                (p.name, p.kind, p.default) for p in signature(fn).parameters.values()
            ]

        assert args(method) == args(getattr(service, key)), key


def test_scoped_chunk_links():
    w = Workspace("demo")
    kb = "00000000-0000-4000-8000-000000000012"
    w.repo.kbs[kb] = {}
    scope = w.repo.scope(kb)
    src = w.inbox.create(kb, "课程群", "group", "Asia/Shanghai")
    text = (Path(__file__).parents[2] / "tests/chat-demo.txt").read_text("utf8")
    doc = w.inbox.import_text(
        kb, src["source_id"], text + "2026-12-23 10:00 | 张老师 | " + "字" * 501
    )
    filters = {"source_id": src["source_id"]}
    hits = w.rag.retrieve(scope, "报告", 10, filters)
    assert len(w.inbox.candidates(scope, filters)) == 7
    assert {h["chat"]["sender"] for h in hits} == {"张老师"}
    assert not w.rag.retrieve(scope, "报告")
    filtered = w.rag.retrieve(
        scope, "字", 10, dict(filters, start_at="2026-12-23T00:00:00+08:00")
    )
    assert len(filtered) == 2
    assert len({h["chat"]["msg_id"] for h in filtered}) == 1
    assert all(
        any(h["chunk"] == prev for prev, _ in w.inbox.candidates(scope, filters))
        for h in filtered
    )

    def validate(model, value):
        Draft202012Validator(
            {"components": SPEC["components"], "$ref": "#/components/schemas/" + model},
            format_checker=FormatChecker(),
        ).validate(value)

    for hit in hits:
        validate("Hit", hit)
        for link in w.inbox.links[hit["chat"]["msg_id"]]:
            validate("ChunkMessage", link)
    w.remove(doc["doc_id"])
    assert (
        not w.inbox.links
        and not w.inbox.indices
        and not w.rag.retrieve(scope, "报告", filters=filters)
    )


def test_real_adapter_never_falls_back():
    with pytest.raises(ContractError) as exc:
        RealRagService(None, None, None).retrieve(
            {}, "private", filters={"source_id": "unknown"}
        )
    assert exc.value.code == "INDEX_UNAVAILABLE"
