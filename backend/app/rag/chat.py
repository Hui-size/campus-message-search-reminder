"""Scoped chat retrieval. Only authorized message slices may enter ranking or prompts."""

import re
from datetime import datetime

from app.contracts import ChatFilters, ChatReader, ContractError, Scope

CHANGE = re.compile(
    r"改到|改为|改至|调整为|推迟|延期|延至|提前|取消|更正|不再|另行通知"
)
DETAIL = re.compile(r"交到|上传至|发到|格式|地点|链接|邮箱|平台|学习通")
ACTION = re.compile(r"提交|报名|答辩|集合|开会|考试|上交|缴费|截止")
GROUP = re.compile(r"[一二三四五六七八九十红黄蓝绿白黑甲乙丙丁A-Z0-9]组")
TOPIC = re.compile(r"报告|作业|答辩|报名|论文|考试|会议|材料|申请|缴费|比赛|实验|项目")
UNCERTAIN = re.compile(r"待定|另行通知|可能|也许|下周再|暂缓|取消|不确定")


def question_scopes(filters):
    """Split a question into independently authorized chat scopes."""
    if filters is None:
        return []
    base = dict(filters)
    extra = base.pop("additional_source_ids", [])
    base.pop("include_attachments", None)
    bounds(base)
    ids = [base["source_id"], *extra]
    if len(ids) != len(set(ids)):
        raise ContractError("VALIDATION_ERROR", "检索来源不能重复")
    return [dict(base, source_id=sid) for sid in ids]


def bounds(filters):
    try:
        if not filters.get("source_id") or set(filters) - {
            "source_id",
            "sender",
            "start_at",
            "end_at",
        }:
            raise ValueError
        start, end = (
            datetime.fromisoformat(filters[k]) if k in filters else None
            for k in ("start_at", "end_at")
        )
        if any(t is not None and t.tzinfo is None for t in (start, end)) or (
            start and end and start >= end
        ):
            raise ValueError
        return start, end
    except (ValueError, TypeError, AttributeError):
        raise ContractError(
            "VALIDATION_ERROR", "请检查聊天来源和带时区的时间范围"
        ) from None


def terms(text):
    result = set()
    for part in re.findall(r"[\u4e00-\u9fff]+|[a-z0-9]+", text.lower()):
        if part.isascii():
            result.add(part)
        else:
            result.update(part[i : i + 2] for i in range(len(part) - 1))
    return result - {
        "什么",
        "时候",
        "怎么",
        "哪里",
        "哪个",
        "请问",
        "老师",
        "可以",
        "同学",
        "通知",
        "时间",
        "是否",
        "后来",
        "最后",
        "需要",
        "提交",
        "截止",
        "任务",
        "改到",
        "几点",
    }


def compatible(a, b):
    for pattern in (GROUP, TOPIC):
        left, right = set(pattern.findall(a)), set(pattern.findall(b))
        if left and right and left.isdisjoint(right):
            return False
    return True


def relevant(query, text):
    if not compatible(query, text):
        return False
    return (
        query.strip() in {"周报", "聊天摘要", "待办汇总"}
        or query.strip() in text
        or bool(terms(query) & terms(text))
        or (
            any(
                w in query
                for w in ("文件", "交到", "交什么", "格式", "交到哪", "怎么交")
            )
            and bool(DETAIL.search(text) or "提交" in text)
        )
        or bool(re.search("改期|改到|延期|改至|取消", query) and CHANGE.search(text))
    )


class ChatPool:
    """Use reader order (sent_at, seq), and rebind each citation to its original row."""

    def __init__(self, reader: ChatReader, scope: Scope, filters: ChatFilters):
        start, end = bounds(filters)
        rows = {}
        for row in reader.select(scope, filters):
            sent = datetime.fromisoformat(row["sent_at"])
            if (
                any(row[k] != scope[k] for k in ("user_id", "kb_id"))
                or row["source_id"] != filters["source_id"]
                or ("sender" in filters and row["sender"] != filters["sender"])
                or (start and sent < start)
                or (end and sent >= end)
            ):
                continue
            rows[row["msg_id"]] = row
        self.pairs = []
        self.chunks = {}
        self.order = {}
        if not rows:
            return
        for chunk, cite in reader.candidates(scope, filters):
            row = rows.get(cite["msg_id"])
            if not row or any(
                chunk[k] != row[k] for k in ("user_id", "kb_id", "doc_id")
            ):
                continue
            cid = chunk["chunk_id"]
            if (
                cite["chunk_id"] != cid
                or cite["source_id"] != row["source_id"]
                or cite["doc_id"] != row["doc_id"]
            ):
                continue
            # A shared chunk can also contain an unselected sender. Never copy its full text.
            text = cite["excerpt"]
            if not text or text not in row["body"]:
                text = row["body"][:500]
            safe = dict(chunk, text=text, source=cite["source"])
            bound = dict(
                cite, excerpt=text, sender=row["sender"], sent_at=row["sent_at"]
            )
            self.pairs.append((safe, bound))
            self.order[(cid, row["msg_id"])] = (
                datetime.fromisoformat(row["sent_at"]),
                row["seq"],
                chunk["chunk_index"],
            )
        self.pairs.sort(key=lambda p: self.order[p[0]["chunk_id"], p[1]["msg_id"]])
        for chunk, _ in self.pairs:
            cid = chunk["chunk_id"]
            if cid in self.chunks:
                self.chunks[cid]["text"] += "\n" + chunk["text"]
            else:
                self.chunks[cid] = chunk.copy()

    def select(self, query, ranked, fused, threshold, limit):
        if not self.pairs or limit <= 0 or not query.strip():
            return []

        def score(i):
            chunk, cite = self.pairs[i]
            return ranked.get((chunk["chunk_id"], cite["msg_id"]), 0)

        def text(i):
            return self.pairs[i][0]["text"]

        def meta(i):
            return self.pairs[i][1]

        indices = list(range(len(self.pairs)))
        seeds = [
            i for i in indices if score(i) >= threshold and compatible(query, text(i))
        ]
        if not seeds:
            return []
        seeds.sort(key=lambda i: (-len(terms(query) & terms(text(i))), -score(i), i))
        # Look for a task and its amendments, not just the highest scoring fragment.
        anchor = next(
            (i for i in seeds if ACTION.search(text(i)) or CHANGE.search(text(i))),
            seeds[0],
        )
        sender = meta(anchor)["sender"]
        related = []
        for i in indices:
            if (
                meta(i)["sender"] != sender
                or not compatible(text(anchor), text(i))
                or not compatible(query, text(i))
            ):
                continue
            if (
                i == anchor
                or terms(text(anchor)) & terms(text(i))
                or (
                    abs(i - anchor) <= 2
                    and CHANGE.search(text(i))
                    and not TOPIC.search(text(i))
                )
            ):
                related.append(i)
        changes = [i for i in related if CHANGE.search(text(i))]
        originals = [i for i in related if ACTION.search(text(i)) and i not in changes]
        main = originals[0] if originals else anchor
        details = [
            i
            for i in indices
            if meta(i)["sender"] == sender
            and 0 < i - main <= 3
            and DETAIL.search(text(i))
            and not CHANGE.search(text(i))
            and compatible(text(main), text(i))
            and compatible(query, text(i))
            and (
                datetime.fromisoformat(meta(i)["sent_at"])
                - datetime.fromisoformat(meta(main)["sent_at"])
            ).total_seconds()
            <= 3600
        ]
        priority = (
            ([changes[-1], main] if changes else [anchor, main])
            + changes[::-1]
            + details
            + seeds
        )
        chosen = list(dict.fromkeys(priority))[:limit]
        hits = []
        for i in sorted(chosen):
            chunk, cite = self.pairs[i]
            hits.append(
                dict(
                    chunk=chunk,
                    chat=dict(cite, ref=len(hits) + 1),
                    rrf_score=fused.get(chunk["chunk_id"], 0.0),
                    rerank_score=float(score(i)),
                )
            )
        return hits


def warnings_for(sources, filters):
    if not filters:
        return []
    notices = []
    if len(filters) > 1:
        notices.append("仅依据当前筛选范围，不能据此确认范围外是否另有变更。")
    texts = [s["excerpt"] for s in sources]
    if any(UNCERTAIN.search(t) for t in texts) or any(
        not compatible(a, b) for a in texts for b in texts
    ):
        notices.append("通知存在歧义或可能涉及不同事项，请核对原消息。")
    return notices
