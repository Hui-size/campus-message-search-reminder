"""Manual, billable evaluation on synthetic data. No production workspace or collection."""

import asyncio
import os
import sys
from pathlib import Path
from uuid import uuid4

if __name__ == "__main__" and sys.argv[1:] != ["--allow-paid"]:
    raise SystemExit("真实调用需显式传入 --allow-paid")

from rag_live import CachedProvider

from app.core.config import uid
from app.rag.qa import local_evidence
from app.rag.real import RealRagService
from app.rag.retrieval.milvus import MilvusIndex
from app.services.workspace import Workspace


async def evaluate(index):
    provider = CachedProvider()
    w = Workspace(
        "qa",
        rag_factory=lambda repo, reader: RealRagService(
            repo, index, provider, reader=reader
        ),
    )
    kb = uid()
    w.repo.kbs[kb] = {}
    scope = w.repo.scope(kb)

    def group():
        return w.inbox.create(kb, "软件工程课程群", "group", "Asia/Shanghai")[
            "source_id"
        ]

    a, b = group(), group()
    sample = (
        (Path(__file__).resolve().parents[2] / "tests/chat-demo.txt")
        .read_text("utf8")
        .strip()
    )
    extra = "2026-12-23 10:00 | 张老师 | 蓝组报告再次改至 12 月 29 日 16:00 截止。"
    other = "2026-12-21 10:00 | 张老师 | 蓝组项目报告仅在北楼 302 提交。"
    await asyncio.to_thread(w.import_chat, kb, a, sample)
    second = await asyncio.to_thread(w.import_chat, kb, b, other)
    base = {"source_id": a}
    midnight = "2026-12-22T00:00:00+08:00"
    question = "老师让蓝组交的那个文件，最后什么时候交，交到哪？"
    cases = [
        (question, base, "134"),
        ("蓝组项目报告何时提交？", dict(base, sender="张老师", end_at=midnight), "1"),
        ("蓝组报告改到什么时候？", dict(base, start_at=midnight), "4"),
        ("蓝组项目报告在哪里提交？", {"source_id": b}, "B"),
        ("蓝组报告改到什么时候？", dict(base, sender="不存在"), "-"),
        ("蓝组报告改到什么时候？", dict(base, end_at="2026-12-21T02:00:00Z"), "-"),
        ("草莓蛋糕怎么制作？", base, "-"),
        ("蓝组报告改到什么时候？", base, "146"),
        (
            "蓝组报告改到什么时候？",
            dict(base, start_at="2026-12-22T01:00:00Z", end_at="2026-12-23T02:00:00Z"),
            "4",
        ),
        ("蓝组项目报告在哪里提交？", {"source_id": b}, "-"),
    ]
    failures = []
    for n, (q, filters, expected) in enumerate(cases, 1):
        if n == 8:
            await asyncio.to_thread(w.import_chat, kb, a, extra)
        if n == 10:
            w.remove(second["doc_id"])
        labels, messages = {}, {}
        for f in (a, b):
            for i, row in enumerate(w.inbox.select(scope, {"source_id": f}), 1):
                messages[row["msg_id"]] = "B" if f == b else str(i)
            for c, cite in w.inbox.candidates(scope, {"source_id": f}):
                cid = c["chunk_id"]
                labels[cid] = labels.get(cid, "") + messages[cite["msg_id"]]
        hits, trace = await asyncio.to_thread(w.rag.diagnose, scope, q, 3, filters)
        evidence = local_evidence(hits, filters)

        def order(ids):
            return "/".join(labels[i] for i in ids) or "-"

        refs = "".join(messages[h["chat"]["msg_id"]] for h in hits) or "-"
        ok = refs in {"1", "13"} if n == 2 else refs == expected
        allowed = {c["chunk_id"] for c, _ in w.inbox.candidates(scope, filters)}
        assert set(trace["bm25"]) | set(trace["milvus"]) <= allowed
        assert all(h["chunk"]["chunk_id"] in allowed for h in hits)
        scores = (
            " ".join(f"{labels[k]}={v:.3f}" for k, v in trace["rerank"].items()) or "-"
        )
        print(
            n,
            q,
            order(trace["bm25"]),
            order(trace["milvus"]),
            order(trace["rrf"]),
            scores,
            refs,
            "OK" if ok else "CHECK",
            sep=" | ",
            flush=True,
        )
        if not ok:
            failures.append(n)
        if n == 1 and ok:
            try:
                answer = "".join(
                    [t async for t in w.rag.answer_stream(q, [], evidence)]
                )
                print("ANSWER", answer, flush=True)
                if not all(
                    word in answer
                    for word in ("18:00", "学习通", "PDF", "[1]", "[2]", "[3]")
                ):
                    failures.append("answer citations")
            except Exception as exc:
                print("Generation failed", type(exc).__name__)
                failures.append("answer")
    assert not failures, failures


if __name__ == "__main__":
    from dotenv import load_dotenv
    from pymilvus import MilvusClient

    if os.getenv("RAG_ENV"):
        load_dotenv(os.environ["RAG_ENV"])
    client = MilvusClient(
        uri=os.getenv("MILVUS_URI", "http://localhost:19530"), timeout=10
    )
    name = "msks_chat_qa_" + uuid4().hex
    try:
        if client.has_collection(name):
            raise RuntimeError("collection exists")
        try:
            asyncio.run(evaluate(MilvusIndex(client, name)))
        finally:
            if client.has_collection(name):
                client.drop_collection(name, timeout=30)
            assert not client.has_collection(name)
            print("Temporary collection removed")
    finally:
        client.close()
