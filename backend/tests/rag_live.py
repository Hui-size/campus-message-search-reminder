"""手动联调，需显式允许付费调用。使用随机隔离集合和自制合成数据。"""

import asyncio
import os
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.contracts import ContractError
from app.core.config import uid
from app.db.memory import MemoryRepository

if __name__ == "__main__" and sys.argv[1:] != ["--allow-paid"]:
    raise SystemExit("真实调用会计费，需手动添加 --allow-paid")

from app.providers.paratera import Paratera
from app.rag.qa import local_evidence
from app.rag.real import RealRagService
from app.rag.retrieval.milvus import MilvusIndex

SAMPLES = [
    ("A", "蓝组答辩地点为松林楼307室。答辩开始时间是周三上午九点。"),
    ("B", "青禾奖学金申请截止日期为十月十五日，申请材料提交至学生处。"),
    ("C", "图书馆遗失校园卡后，请到一楼服务台办理挂失。"),
    ("D", "实验室设备损坏时，应填写维修登记单并联系值班老师。"),
    ("E", "蓝组答辩地点为竹园楼101室。"),
]
QUESTIONS = [
    ("蓝组答辩地点在哪里？", "A", None),
    ("青禾奖学金申请截止日期是哪天？", "B", None),
    ("我把校园卡弄丢了，应该去哪里报失？", "C", None),
    ("做实验的仪器坏了要怎么报修？", "D", None),
    ("几点开始？", "A", ("蓝组答辩在哪？", "松林楼307室。")),
    ("材料递交给谁？", "B", ("青禾奖学金什么时候截止？", "十月十五日。")),
    ("火星的卫星有几颗？", "-", None),
    ("如何制作草莓蛋糕？", "-", None),
    ("蓝组答辩地点在哪里？", "E", None),
    ("蓝组答辩地点在哪里？", "-", None),
]


class CachedProvider(Paratera):
    def __init__(self):
        super().__init__()
        self.cache = {}

    def embed_sync(self, texts):
        missing = list(dict.fromkeys(t for t in texts if t not in self.cache))
        if missing:
            self.cache.update(zip(missing, super().embed_sync(missing), strict=True))
        return [self.cache[t] for t in texts]


async def evaluate(index):
    repo = MemoryRepository("qa")
    kb, other = uid(), uid()
    repo.kbs = {kb: {}, other: {}}
    model = CachedProvider()
    rag = RealRagService(repo, index, model)
    names = {}
    keys = {}
    await asyncio.to_thread(model.embed_sync, [text for _, text in SAMPLES])
    for label, text in SAMPLES:
        key = keys[label] = dict(
            repo.scope(other if label == "E" else kb), doc_id=uid()
        )
        cid = uid()
        names[cid] = label
        chunk = dict(
            key, chunk_id=cid, chunk_index=0, text=text, source="通知.md", page=None
        )
        repo.docs[key["doc_id"]] = dict(key, status="parsing")
        repo.begin_index(key, [chunk])
        for _ in range(2 if label == "A" else 1):
            count = await asyncio.to_thread(rag.index_documents, key, [chunk])
            assert count == 1
        repo.docs[key["doc_id"]]["status"] = "ready"

    def count_rows():
        return index.client.query(
            index.name,
            filter="",
            output_fields=["count(*)"],
            consistency_level="Strong",
            timeout=15,
        )[0]["count(*)"]

    assert count_rows() == 5
    try:
        rag.retrieve({"user_id": uid(), "kb_id": kb}, "越权")
    except ContractError as exc:
        assert exc.code == "NOT_FOUND"
    else:
        raise AssertionError("missing access check")
    failures = []
    answer = ""
    for number, (q, expected, pair) in enumerate(QUESTIONS, 1):
        if number == 10:
            repo.docs[keys["A"]["doc_id"]]["status"] = "deleting"
            for _ in range(2):
                await asyncio.to_thread(rag.delete_document, keys["A"])
            assert count_rows() == 4
            assert index.search(
                repo.scope(other), [keys["E"]["doc_id"]], model.cache[q]
            )
        history = (
            []
            if not pair
            else [
                {"role": "user", "content": pair[0]},
                {"role": "assistant", "content": pair[1]},
            ]
        )
        query = await rag.rewrite(q, history)
        hits, trace = await asyncio.to_thread(
            rag.diagnose, repo.scope(other if number == 9 else kb), query
        )
        refs = local_evidence(hits)
        if number == 1:
            answer = "".join(
                [part async for part in rag.answer_stream(q, history, refs)]
            )
        if not hits:
            assert "没有找到" in "".join(
                [p async for p in rag.answer_stream(q, history, refs)]
            )

        def order(ids):
            return " ".join(names[i] for i in ids) or "-"

        selected = order(s["chunk_id"] for s in refs["sources"])
        scores = " ".join(f"{names[c]}={s:.4f}" for c, s in trace["rerank"].items())
        if selected != expected or (
            number == 1 and ("307" not in answer or "[1]" not in answer)
        ):
            failures.append(number)
        verdict = "复核" if number in failures else "通过"
        row = [
            str(number),
            q,
            query,
            expected,
            order(trace["bm25"]),
            order(trace["milvus"]),
            order(trace["rrf"]),
            scores,
            selected,
            verdict,
        ]
        print(
            "| "
            + " | ".join(v.replace("|", "/").replace("\n", " ") for v in row)
            + " |",
            flush=True,
        )
    print("ANSWER", answer, flush=True)
    if failures:
        raise AssertionError(f"检查案例 {failures}")


if __name__ == "__main__":
    from dotenv import load_dotenv
    from pymilvus import MilvusClient

    if os.environ.get("RAG_ENV"):
        load_dotenv(os.environ["RAG_ENV"])
    client = MilvusClient(
        uri=os.getenv("MILVUS_URI", "http://localhost:19530"), timeout=10
    )
    name = "msks_qa_" + uuid4().hex
    try:
        if client.has_collection(name):
            raise RuntimeError("test collection already exists")
        try:
            asyncio.run(evaluate(MilvusIndex(client, name)))
        finally:
            if client.has_collection(name):
                client.drop_collection(name, timeout=30)
            assert not client.has_collection(name)
    finally:
        client.close()
