import asyncio
import re
from datetime import datetime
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

from app.core.timefmt import BEIJING, format_beijing

from .chat import ChatPool, bounds, relevant, warnings_for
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


_OVERVIEW = re.compile(
    r"(?:请问[，,]?\s*)?(?:在?(?P<before>[12]\d{3})年[，,]?\s*)?"
    r"(?P<sender>[^，。？！,!?\s]{1,24}?)\s*(?:在?(?P<after>[12]\d{3})年\s*)?"
    r"(?:最近)?(?:都)?(?:发|说|发布)了"
    r"(?:哪些|什么)(?:内容|消息|通知)?[？?。]?"
)


def sender_overview(reader, scope, filters, sender, limit=10, *, year=None):
    """按已授权原消息列出发言，不因正文和概览问题的语义相似度低而漏掉通知。"""
    prefix = ""
    if year:
        start, end = bounds(filters)
        lower = datetime(int(year), 1, 1, tzinfo=BEIJING)
        upper = datetime(int(year) + 1, 1, 1, tzinfo=BEIJING)
        lower = max(lower, start) if start else lower
        upper = min(upper, end) if end else upper
        if lower >= upper:
            return f"{year}年与当前筛选时间没有交集，请调整问答时间范围。", []
        filters = dict(filters, start_at=lower.isoformat(), end_at=upper.isoformat())
        prefix = f"{year}年，"
    pool = ChatPool(reader, scope, filters)
    names = {cite["sender"] for _, cite in pool.pairs}
    if sender == "老师":
        teachers = {name for name in names if name.endswith("老师")}
        if len(teachers) > 1:
            return "当前范围有多位老师，请在筛选条件中指定发送人后再问。", []
        if teachers:
            sender = next(iter(teachers))
    messages = {}
    for _, cite in pool.pairs:
        if cite["sender"] == sender:
            # 长消息可有多个分块，保留首段并通过引用查看全文。
            messages.setdefault(cite["msg_id"], cite)
    if not messages:
        return prefix + "当前会话和筛选范围内没有找到该发送人的消息，请核对发送人名称或时间范围。", []
    sources = [
        dict(cite, ref=i)
        for i, cite in enumerate(list(messages.values())[-limit:], 1)
    ]
    lines = [f"{prefix}当前范围内{sender}共发了 {len(messages)} 条消息，以下为最近 {len(sources)} 条摘录（北京时间）。"]
    for item in sources:
        lines.append(f"[{item['ref']}] {format_beijing(item['sent_at'])}  {item['excerpt']}")
    return "\n".join(lines), sources


async def prepare_answer(workspace, reader, scope, question, recent, filters, mode, tools=None):
    match = _OVERVIEW.fullmatch(question.strip()) if filters else None
    if match and not re.search(r"群里|群聊|群$|今天|昨天|本周|上周|最近|大家", match["sender"]):
        text, sources = await asyncio.to_thread(
            sender_overview, reader, scope, filters, match["sender"],
            year=match["before"] or match["after"],
        )

        async def overview_stream():
            yield text

        return {"sources": sources, "warnings": warnings_for(sources, filters)}, overview_stream()

    from app.agent.assistant import plan_turn

    result = await plan_turn(workspace.agent, reader, scope, question, filters)
    if result is not None:
        text, evidence, actions = result
        if tools is not None:
            tools.update(actions)

        async def tool_stream():
            yield text

        return evidence, tool_stream()

    query = await workspace.rag.rewrite(question, recent)
    if mode == "hybrid":
        evidence = await workspace.agent.collect(scope, query, question)
    else:
        hits = await asyncio.to_thread(workspace.rag.retrieve, scope, query, filters=filters)
        evidence = local_evidence(hits, filters)
    return evidence, workspace.rag.answer_stream(question, recent, evidence)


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
