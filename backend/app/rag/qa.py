import asyncio
import re
from collections import Counter
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import datetime, timedelta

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

from .chat import ChatPool, question_scopes, relevant, warnings_for
from .chat_context import EVENT, event_period, follow_topic, related, search_query
from .chat_dates import normalize
from .chat_query import Lookup, clarify, interpret, narrow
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


def sender_overview(reader, scope, filters, sender, limit=10, *, period=""):
    lookup = Lookup(senders=(sender,) if sender else (), limit=limit, kind="overview")
    return message_lookup(reader, scope, filters, lookup, period)


def message_lookup(reader, scope, filters, lookup, period):
    """Compute statistics over authorized messages, never over ranked top-k chunks."""
    if lookup.compare:
        sections, sources = [], []
        for window in lookup.compare:
            part = replace(lookup, kind="count", window=window, compare=())
            scoped = narrow(filters, part)
            if part.error:
                return part.error, []
            text, refs = message_lookup(reader, scope, scoped, part, window.label)
            sections.append(
                text.splitlines()[0]
                + "".join(f"[{len(sources) + ref['ref']}]" for ref in refs)
            )
            for ref in refs:
                sources.append(dict(ref, ref=len(sources) + 1))
        return "\n".join(sections), sources
    parts = question_scopes(filters)
    prefix = f"{period}，" if period else ""
    wanted = set(lookup.senders)
    citations = [
        cite for part in parts for _, cite in ChatPool(reader, scope, part).pairs
    ]
    citations.sort(key=lambda c: datetime.fromisoformat(c["sent_at"]))
    if wanted == {"老师"}:
        teachers = {c["sender"] for c in citations if c["sender"].endswith("老师")}
        if len(teachers) > 1 and not period and lookup.kind == "overview":
            return "当前范围有多位老师，请在问题里写明老师姓名。", []
        wanted = teachers or wanted
    messages = {}
    terms = (lookup.keyword.casefold(),)
    if lookup.conceptual:
        terms += related(lookup.keyword)
    for cite in citations:
        if wanted and cite["sender"] not in wanted:
            continue
        if lookup.keyword and not any(
            term in cite["excerpt"].casefold() for term in terms
        ):
            continue
        messages.setdefault(cite["msg_id"], cite)
    if not messages:
        if lookup.keyword:
            return prefix + f"所选范围没有包含“{lookup.keyword}”的原消息。", []
        if wanted:
            return prefix + "当前会话中没有找到该发送人的消息，请核对姓名和日期。", []
        return prefix + "所选会话中没有该时段的消息。", []
    rows = list(messages.values())
    counts = Counter(c["sender"] for c in rows)
    kind, limit = lookup.kind, lookup.limit
    sender = next(iter(wanted)) if len(wanted) == 1 else ""
    if lookup.keyword:
        prefix += (
            f"与“{lookup.keyword}”相关的消息中，"
            if len(terms) > 1
            else f"包含“{lookup.keyword}”的消息中，"
        )
    if sender:
        heading = f"{prefix}当前范围内{sender}共发了 {len(rows)} 条消息"
    else:
        heading = (
            f"{prefix}所选会话共有 {len(rows)} 条消息，涉及 {len(counts)} 位发送人"
        )
    lines = [heading + "。"]
    if lookup.ordinal:
        if abs(lookup.ordinal) > len(rows):
            return heading + "，没有对应序号的消息。", []
        index = lookup.ordinal - 1 if lookup.ordinal > 0 else lookup.ordinal
        sample = [rows[index]]
    elif kind in ("ranking", "people") or (
        len(wanted) > 1 and kind in ("overview", "count")
    ):
        size = lookup.rank_limit or 20
        leaders = sorted(
            counts.items(), key=lambda pair: pair[1], reverse=not lookup.ascending
        )[:size]
        if lookup.ascending:
            lines.append(
                "从少到多，发言最少的是"
                + "、".join(name for name, n in counts.items() if n == leaders[0][1])
                + f"（{leaders[0][1]} 条）。"
            )
        if lookup.rank_limit:
            limit = size
        lines.append(
            "按发言数排列：" + "、".join(f"{name} {n} 条" for name, n in leaders)
        )
        if len(counts) > len(leaders):
            lines.append(f"仅列出前 {size} 位。")
        first = {}
        for row in rows:
            first.setdefault(row["sender"], row)
        sample = [first[name] for name, _ in leaders[:limit]]
    elif kind == "average":
        if lookup.average == "人":
            denominator = len(counts)
            unit = f"按 {denominator} 位实际发言者计算，人均"
        else:
            first_day = datetime.fromisoformat(
                format_beijing(rows[0]["sent_at"])[:10]
            ).date()
            last_day = datetime.fromisoformat(
                format_beijing(rows[-1]["sent_at"])[:10]
            ).date()
            if lookup.window:
                if lookup.window.start.year > 1000:
                    first_day = lookup.window.start.date()
                if lookup.window.end.year < 9999:
                    last_day = (lookup.window.end - timedelta(microseconds=1)).date()
            denominator = (last_day - first_day).days + 1
            unit = f"按 {first_day} 至 {last_day} 共 {denominator} 个自然日计算，日均"
        lines.append(
            f"{unit} {len(rows) / denominator:.2f}".rstrip("0").rstrip(".") + " 条。"
        )
        sample = rows[:2]
    elif kind == "monthly":
        months = Counter(format_beijing(r["sent_at"])[:7] for r in rows)
        peak = (min if lookup.ascending else max)(months.values())
        lines.append(
            ("有发言的月份中最少的是：" if lookup.ascending else "发言最多的月份：")
            + "、".join(m for m, n in months.items() if n == peak)
            + f"（{peak} 条）。"
        )
        lines.append(
            "各月消息数：" + "、".join(f"{m} {n} 条" for m, n in months.items())
        )
        sample = rows[:3]
    elif kind == "first":
        sample = rows[:limit]
    elif kind == "count":
        sample = rows[:1] + (rows[-1:] if len(rows) > 1 else [])
    elif kind == "last" or (sender and kind != "summary"):
        sample = rows[-limit:]
    else:
        sample = (
            rows
            if len(rows) <= limit
            else [rows[i * (len(rows) - 1) // max(1, limit - 1)] for i in range(limit)]
        )
    if kind == "summary":
        lines.append(
            f"时间跨度：{format_beijing(rows[0]['sent_at'])} 至 {format_beijing(rows[-1]['sent_at'])}。"
        )
        topics = (
            "提交",
            "报告",
            "答辩",
            "考试",
            "课程",
            "实验",
            "会议",
            "报名",
            "截止",
            "延期",
            "取消",
            "通知",
            "作业",
            "项目",
            "安排",
        )
        freq = Counter(t for r in rows for t in topics if t in r["excerpt"])
        if freq:
            lines.append(
                "消息中常见的关键词："
                + "、".join(f"{t}（{n} 条）" for t, n in freq.most_common(6))
            )
    sources = [dict(cite, ref=i) for i, cite in enumerate(sample, 1)]
    lines.append(f"以下为 {len(sample)} 条原文摘录（北京时间）。")
    for item in sources:
        label = item["source"] + " · " if len(parts) > 1 else ""
        lines.append(
            f"[{item['ref']}] {label}{format_beijing(item['sent_at'])}  {item['sender']}：{item['excerpt']}"
        )
    return "\n".join(lines), sources


async def scoped_tools(agent, reader, scope, question, parts):
    from app.agent.assistant import plan_turn

    if len(parts) == 1:
        return await plan_turn(agent, reader, scope, question, parts[0])
    # Keep task extraction separate so one group's reply cannot cancel another's task.
    sections, sources, warnings, actions = [], [], [], {}
    for i, part in enumerate(parts, 1):
        result = await plan_turn(agent, reader, scope, question, part)
        if result is None:
            return None
        text, evidence, group_actions = result
        offset = len(sources)
        label = evidence["sources"][0]["source"] if evidence["sources"] else f"会话 {i}"
        text = re.sub(
            r"\[(\d+)\]", lambda m, offset=offset: f"[{int(m[1]) + offset}]", text
        )
        sections.append(f"【{label}】\n{text}")
        sources.extend(dict(s, ref=s["ref"] + offset) for s in evidence["sources"])
        warnings.extend(evidence["warnings"])
        for key, items in group_actions.items():
            actions.setdefault(key, []).extend(items)
    return (
        "\n\n".join(sections),
        {"sources": sources, "warnings": list(dict.fromkeys(warnings))},
        actions,
    )


def retrieve_selected(rag, scope, query, parts):
    if len(parts) == 1:
        return (
            rag.retrieve(scope, query, top_k=7, filters=parts[0])
            if parts[0]
            else rag.retrieve(scope, query)
        )
    if hasattr(rag, "retrieve_many"):
        groups = rag.retrieve_many(scope, query, parts)
    else:
        groups = [rag.retrieve(scope, query, filters=p) for p in parts]
    # Take the first hit from every selected source before adding more context.
    hits = [group[i] for i in range(7) for group in groups if i < len(group)]
    hits = hits[: max(12, len(groups))]
    hits.sort(key=lambda h: h["chat"]["sent_at"] if "chat" in h else "")
    return hits


async def prepare_answer(
    workspace, reader, scope, question, recent, filters, mode, tools=None, *, names=None
):
    if filters:
        if names is None:
            names = {
                row["sender"]
                for part in question_scopes(filters)
                for row in await asyncio.to_thread(reader.select, scope, part)
            }
        note = ""
        error = ""
        if not filters.get("include_attachments") and EVENT.search(normalize(question)):

            def scoped_period():
                return event_period(
                    question,
                    (
                        row
                        for part in question_scopes(filters)
                        for row in reader.select(scope, part)
                    ),
                )

            try:
                question, note = await asyncio.to_thread(scoped_period)
            except ValueError as exc:
                error = str(exc)
        lookup = interpret(question, recent, names)
        if error:
            lookup.error = error
        filters = narrow(filters, lookup)
        if not filters.get("include_attachments"):
            await clarify(workspace.agent.provider, question, lookup)
        if lookup.error or lookup.kind:
            if lookup.error:
                text, sources = lookup.error, []
            else:
                label = lookup.window.label if lookup.window else ""
                text, sources = await asyncio.to_thread(
                    message_lookup, reader, scope, filters, lookup, label
                )

            if (
                lookup.kind == "summary"
                and sources
                and workspace.agent.provider is not None
            ):
                from app.agent.intelligence import read

                reading = await read(
                    workspace.agent.provider, sources, "聊天摘要", question
                )
                if reading.points:
                    text += "\n依据以上摘录归纳：\n" + "\n".join(reading.points)

            if note:
                text = note + "\n" + text

            async def overview_stream():
                yield text

            return {
                "sources": sources,
                "warnings": warnings_for(sources, filters),
            }, overview_stream()

    parts = question_scopes(filters)
    result = None
    if parts and not filters.get("include_attachments"):
        result = await scoped_tools(workspace.agent, reader, scope, question, parts)
    if not parts or filters.get("include_attachments"):
        parts.append(None)
    if result is not None:
        text, evidence, actions = result
        if tools is not None:
            tools.update(actions)

        async def tool_stream():
            yield text

        return evidence, tool_stream()

    if filters and not filters.get("include_attachments"):
        question = follow_topic(question, recent)
    query = await workspace.rag.rewrite(question, recent)
    if filters and not filters.get("include_attachments"):
        query = search_query(query)
    if mode == "hybrid":
        evidence = await workspace.agent.collect(scope, query, question)
    else:
        hits = await asyncio.to_thread(
            retrieve_selected, workspace.rag, scope, query, parts
        )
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
        if all(s["type"] == "chat" for s in evidence["sources"]):
            if re.search("最后|最终|改到|改为|最新|后来|现在|改期", question):
                from .chat_context import latest_change

                change = latest_change(evidence["sources"], "excerpt")
                if change:
                    yield f"最新明确变更 [{change['ref']}] {change['excerpt']}\n"
            yield "按发送时间整理的原消息（北京时间）\n"
            for item in evidence["sources"]:
                sent_at = format_beijing(item["sent_at"])
                yield f"[{item['ref']}] {sent_at} {item['sender']}：{item['excerpt']}\n"
            return
        yield "模拟回答 · 以下为示例摘录\n"
        for item in evidence["sources"]:
            yield f"[{item['ref']}] {item.get('excerpt', item.get('summary'))}\n"
