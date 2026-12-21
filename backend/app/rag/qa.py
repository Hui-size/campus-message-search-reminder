from typing import AsyncIterator
from app.contracts import Scope, Hit, Evidence, HistoryItem
from .indexing import MockIndex
from .retrieval.mock import rank


def local_evidence(hits):
    return dict(
        sources=[
            dict(
                type="local",
                ref=i,
                doc_id=c["doc_id"],
                chunk_id=c["chunk_id"],
                source=c["source"],
                page=c["page"],
                excerpt=c["text"],
            )
            for i, c in enumerate((h["chunk"] for h in hits), 1)
        ],
        warnings=[],
    )


class RagService(MockIndex):
    def retrieve(self, scope: Scope, query: str, top_k: int = 3) -> list[Hit]:
        return rank(self.repo.ready_chunks(scope), query, top_k)

    async def rewrite(self, question: str, history: list[HistoryItem]) -> str:
        return question

    async def answer_stream(
        self, question: str, history: list[HistoryItem], evidence: Evidence
    ) -> AsyncIterator[str]:
        if not evidence["sources"]:
            yield "知识库中没有找到足够相关的资料。"
            return
        yield "模拟回答 · 以下为示例摘录\n"
        for item in evidence["sources"]:
            yield f"[{item['ref']}] {item.get('excerpt', item.get('summary'))}\n"
