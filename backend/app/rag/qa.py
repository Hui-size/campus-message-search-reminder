from typing import AsyncIterator

from app.contracts import (
    ChatFilters,
    ChatReader,
    ContractError,
    Evidence,
    HistoryItem,
    Hit,
    Scope,
)

from app.core.timefmt import format_beijing

from .chat import ChatPool, relevant, warnings_for
from .indexing import MockIndex
from .retrieval.mock import rank


def local_evidence(hits: list[Hit], filters: ChatFilters | None = None) -> Evidence:
    sources = []
    for i, hit in enumerate(hits, 1):
        if "chat" in hit:
            sources.append(dict(hit["chat"], ref=i))
            continue
        chunk = hit["chunk"]
        sources.append(
            {
                "type": "local",
                "ref": i,
                "doc_id": chunk["doc_id"],
                "chunk_id": chunk["chunk_id"],
                "source": chunk["source"],
                "page": chunk["page"],
                "excerpt": chunk["text"],
            }
        )
    return {"sources": sources, "warnings": warnings_for(sources, filters)}


class RagService(MockIndex):
    def __init__(self, repo, reader: ChatReader | None = None):
        super().__init__(repo)
        self.reader = reader

    def retrieve(
        self,
        scope: Scope,
        query: str,
        top_k: int = 3,
        filters: ChatFilters | None = None,
    ) -> list[Hit]:
        if filters is not None:
            if self.reader is None:
                raise ContractError("INDEX_UNAVAILABLE", "未配置聊天检索")
            pool = ChatPool(self.reader, scope, filters)
            scores = {
                (chunk["chunk_id"], cite["msg_id"]): (
                    0.9 if relevant(query, chunk["text"]) else 0.0
                )
                for chunk, cite in pool.pairs
            }
            return pool.select(
                query,
                scores,
                {cid: 2 / (61 + i) for i, cid in enumerate(pool.chunks)},
                0.5,
                top_k,
            )
        return rank(self.repo.ready_chunks(scope), query, top_k)

    async def rewrite(self, question: str, history: list[HistoryItem]) -> str:
        if history and any(
            w in question
            for w in (
                "后来",
                "那",
                "几点",
                "在哪",
                "交到",
                "改到",
                "什么格式",
                "什么时候",
            )
        ):
            return (
                history[-2]["content"] + " " + question
                if len(history) >= 2
                else question
            )
        return question

    async def answer_stream(
        self, question: str, history: list[HistoryItem], evidence: Evidence
    ) -> AsyncIterator[str]:
        if not evidence["sources"]:
            yield "知识库中没有找到足够相关的资料。"
            return
        if evidence["sources"][0]["type"] == "chat":
            yield "按发送时间整理的原消息（北京时间）\n"
            for item in evidence["sources"]:
                sent_at = format_beijing(item["sent_at"])
                yield f"[{item['ref']}] {sent_at} {item['sender']}：{item['excerpt']}\n"
            return
        yield "模拟回答 · 以下为示例摘录\n"
        for item in evidence["sources"]:
            yield f"[{item['ref']}] {item.get('excerpt', item.get('summary'))}\n"
