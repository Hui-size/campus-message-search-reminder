"""Scoped chat retrieval. Only authorized message slices may enter ranking or prompts."""

import re
from datetime import datetime

from app.contracts import ChatFilters, ChatReader, ContractError, Scope

CHANGE = re.compile(
    r"改到|改为|改至|调整为|推迟|延期|延至|提前|取消|更正|不再|另行通知|改用|关闭|不变|调整至|变更|最终|重新确认"
)
DETAIL = re.compile(
    r"交到|上传至|发到|格式|地点|链接|邮箱|平台|学习通|命名|文件名|模板|封面|分钟|纸质|附件"
)
ACTION = re.compile(r"提交|报名|答辩|集合|开会|考试|上交|缴费|截止")
GROUP = re.compile(r"[一二三四五六七八九十红黄蓝绿白黑甲乙丙丁A-Z0-9]组")
TOPIC = re.compile(
    r"报告(?!厅)|作业|答辩|报名|论文|考试|会议|申请|缴费|比赛|实验(?!楼)|项目|运动会|迎新|修订版|彩排"
)
QUESTION = re.compile(r"[?？]|吗[。！]?$|怎么办|哪[个里儿]|多少|是否|有没有")
FACETS = tuple(
    map(
        re.compile,
        (
            r"地点|哪里|哪儿|在哪|位置|教室|会场|楼|室|厅",
            r"时间|几点|何时|哪天|截止|日期|[时点]|\d[:：]\d",
            r"交到|交哪|发到|上传|平台|提交方式|邮箱|链接|怎么交",
            r"格式|类型|PDF|Word|压缩包",
            r"命名|文件名|名字|叫啥",
            r"封面|模板|样式",
            r"多久|时长|分钟|多长",
            r"纸质|打印|电脑|携带|带什么",
        ),
    )
)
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

        indices = range(len(self.pairs))
        query_terms = terms(query)
        groups = set(GROUP.findall(query))
        topics = set(TOPIC.findall(query))
        facets = [pattern for pattern in FACETS if pattern.search(query)]
        codes = set(re.findall(r"\b[a-z]+-?\d+\b", query.casefold(), flags=re.ASCII))
        overlaps = {}
        seeds = []
        # A second pass over scoped slices recovers exact entities that fell
        # outside the vector/BM25 cut. Never infer relevance from a group alone.
        for i in indices:
            body = text(i)
            if not compatible(query, body):
                continue
            shared = query_terms & terms(body)
            strong = bool(
                codes
                and codes.intersection(
                    re.findall(r"\b[a-z]+-?\d+\b", body.casefold(), flags=re.ASCII)
                )
            )
            if (
                score(i) >= threshold
                or strong
                or (
                    groups.intersection(shared)
                    and not TOPIC.search(body)
                    and (CHANGE.search(body) or any(p.search(body) for p in facets))
                )
                or (
                    len(shared - groups) >= 2
                    and any(
                        query[j : j + 3] in body and query[j : j + 2] in shared
                        for j in range(len(query) - 2)
                    )
                )
            ):
                overlaps[i] = shared
                seeds.append(i)
        if not seeds:
            return []

        def rank(i):
            body = text(i)
            return (
                len(overlaps[i] - groups)
                + 2 * len(groups.intersection(GROUP.findall(body)))
                + 2 * len(topics.intersection(TOPIC.findall(body)))
                + sum(bool(p.search(body)) for p in facets)
                + score(i)
                - int(bool(QUESTION.search(body)))
            )

        seeds.sort(key=rank, reverse=True)
        chosen = []
        used = set()

        def add(i):
            key = (meta(i)["msg_id"], text(i))
            if key not in used and len(chosen) < limit:
                chosen.append(i)
                used.add(key)

        # Reserve evidence for every explicitly compared group before filling
        # remaining slots. Only carry a thread across nearby, compatible replies.
        for group in dict.fromkeys(GROUP.findall(query)):
            options = [
                i for i in seeds if group in text(i) and not QUESTION.search(text(i))
            ]
            if options:
                add(options[0])
                if len(groups) > 1 or CHANGE.search(query):
                    amendments = [i for i in options if CHANGE.search(text(i))]
                    if amendments:
                        add(max(amendments))

        anchor = seeds[0]
        add(anchor)
        primary = set(TOPIC.findall(text(anchor))) & topics
        specific = overlaps[anchor] - groups - topics
        qualifiers = {
            query[m.start() - 2 : m.start()]
            for m in TOPIC.finditer(query)
            if m.start() >= 2
            and query[m.start() - 2 : m.start()] in specific
            and query[m.start() - 2 : m.start()] in text(anchor)
            and not groups
        }

        def connected(i):
            if i == anchor or query.strip() in text(i):
                return True
            body = text(i)
            if not compatible(query, body):
                return False
            shared = terms(body) & query_terms
            if groups and not groups.intersection(GROUP.findall(body)):
                return False
            if qualifiers and not shared.intersection(qualifiers):
                return False
            if (
                groups
                and not TOPIC.search(body)
                and (CHANGE.search(body) or any(p.search(body) for p in facets))
            ):
                return True
            if topics and not topics.intersection(TOPIC.findall(body)):
                return False
            if primary and not primary.intersection(TOPIC.findall(body)):
                return False
            if (
                not groups
                and not topics
                and len(specific) > 1
                and len(shared & specific) < 2
            ):
                return False
            return bool(shared & specific or shared & topics or shared & groups)

        chain = [i for i in indices if not QUESTION.search(text(i)) and connected(i)]
        events = [i for i in chain if ACTION.search(text(i)) or CHANGE.search(text(i))]
        if events:
            add(events[-1])
            add(events[0])
            for i in reversed(events):
                if CHANGE.search(text(i)):
                    add(i)

        context = set(chain)
        # Adjacent answers can omit the original subject. Stop at another
        # explicit topic/group, even if the same person posted both notices.
        for i in (
            list(dict.fromkeys(chosen + chain))[:24]
            if topics or groups or len(facets) > 1
            else []
        ):
            for j in range(i + 1, min(i + 5, len(self.pairs))):
                body = text(j)
                delta = datetime.fromisoformat(
                    meta(j)["sent_at"]
                ) - datetime.fromisoformat(meta(i)["sent_at"])
                if (
                    delta.total_seconds() > 86400
                    or not compatible(query, body)
                    or not compatible(text(i), body)
                ):
                    break
                reply = QUESTION.search(text(j - 1)) and delta.total_seconds() <= 3600
                if reply or (
                    meta(j)["sender"] == meta(i)["sender"]
                    and (DETAIL.search(body) or CHANGE.search(body))
                ):
                    context.add(j)
                    if reply and (groups or facets):
                        context.add(j - 1)
        # Fill missing requested details from the scoped thread before
        # falling back to lower-scoring semantic matches.
        for facet in facets:
            options = [
                i
                for i in sorted(context, reverse=True)
                if facet.search(text(i)) and not QUESTION.search(text(i))
            ]
            if options:
                add(options[0])
        for i in sorted(context, reverse=True):
            if not QUESTION.search(text(i)) and (
                CHANGE.search(text(i)) or DETAIL.search(text(i))
            ):
                add(i)
        for i in seeds:
            if i in context or (
                not groups and not topics and rank(i) >= rank(anchor) - 1
            ):
                add(i)
        for i in sorted(context, reverse=True):
            if QUESTION.search(text(i)) and i + 1 in context:
                add(i)
                add(i + 1)
        hits = []
        for i in sorted(chosen):
            chunk, cite = self.pairs[i]
            hits.append(
                {
                    "chunk": chunk,
                    "chat": dict(cite, ref=len(hits) + 1),
                    "rrf_score": fused.get(chunk["chunk_id"], 0.0),
                    "rerank_score": float(score(i)),
                }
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
