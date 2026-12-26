"""Grounded sections for person, comparison, event and assignment reports."""

import re
from collections import Counter, defaultdict

from app.core.timefmt import format_beijing
from app.rag.chat_context import latest_change

from . import intelligence
from .report_digest import PROGRESS, QUESTION, confirmed_line, open_tasks
from .report_scope import CHANGE, GROUP_NAME

ACTION = re.compile(
    "提交|上传|交到|格式|截止|请|负责|领取|回执|命名|文件名|封面|分工|复查|要求"
)
ASSIGNMENT = re.compile(
    r"[^。！？\n]{1,85}(?:由.{1,12}(?:负责|复查|审核|整理)|负责.{1,60}|回执.{1,80}|凭证.{1,80})[^。！？\n]*"
)


def spread(items, limit):
    if len(items) <= limit:
        return items
    return [items[round(i * (len(items) - 1) / (limit - 1))] for i in range(limit)]


def representative(rows, limit):
    unique = list({(r["sender"], r["body"]): r for r in rows}.values())
    priority = [
        r
        for r in unique
        if not QUESTION.search(r["body"])
        and (
            CHANGE.search(r["body"])
            or PROGRESS.search(r["body"])
            or ACTION.search(r["body"])
        )
    ]
    important = {r["msg_id"] for r in priority}
    other = [r for r in unique if r["msg_id"] not in important and len(r["body"]) >= 5]
    chosen = spread(priority, limit)
    left = limit - len(chosen)
    if left:
        chosen += spread(other, left) if left > 1 else other[-1:]
    wanted = {r["msg_id"] for r in chosen or rows[:1]}
    return [r for r in rows if r["msg_id"] in wanted]


class References:
    def __init__(self, chunks):
        self.chunks = chunks
        self.used = {}

    def cite(self, row, excerpt=None, part=None):
        mid = row["msg_id"]
        parts = self.chunks[mid]
        part = part or next(
            (p for p in parts if excerpt and excerpt in p["excerpt"]), parts[0]
        )
        key = (mid, part.get("chunk_id"), part["excerpt"])
        source = self.used.setdefault(key, dict(part, ref=len(self.used) + 1))
        return f"[{source['ref']}]"

    def span(self, row, start, end):
        # Sentences may span more than one indexed slice. Cite each intersecting slice.
        result = ""
        offset = 0
        for part in self.chunks[row["msg_id"]]:
            i = row["body"].find(part["excerpt"], offset)
            if i < 0:
                continue
            offset = i + len(part["excerpt"])
            if i < end and offset > start:
                result += self.cite(row, part=part)
        return result

    def quote(self, row):
        body = " ".join(row["body"].split())
        return f"- {format_beijing(row['sent_at'])} · {row['sender']}：{body[:165]}{'…' if len(body) > 165 else ''} {self.cite(row, body[:80])}"

    def finish(self, lines, warnings):
        lines += ["", "## 参考来源", ""]
        for s in self.used.values():
            text = " ".join(s["excerpt"].split())
            lines.append(
                f"- [{s['ref']}] {s['source']} / {s['sender']} / {format_beijing(s['sent_at'])}：{text}"
            )
        return {
            "markdown": "\n".join(lines),
            "sources": list(self.used.values()),
            "warnings": warnings,
        }


async def summarize(provider, topic, rows, refs):
    """Only send selected, bounded excerpts. Keep provider references local to a batch."""
    points = []
    warnings = []
    if provider is None:
        return points, warnings
    samples = representative(rows, 24) if len(rows) > 24 else rows
    size = 24 if len(rows) <= 24 and sum(len(r["body"]) for r in samples) < 5000 else 12
    for start in range(0, len(samples), size):
        batch = samples[start : start + size]
        inputs = [dict(r, body=r["body"][:500]) for r in batch]
        result = await intelligence.read(provider, inputs, "聊天报告", topic)
        if result.warning:
            warnings.append(result.warning)
        for point in result.points:
            refs_in_point = re.findall(r"\[(\d+)\]", point)
            evidence = [batch[int(i) - 1] for i in refs_in_point]
            cited = " ".join(r["body"][:500] for r in evidence)
            if (
                re.search("需再.{0,2}确认|有待确认|仍需确认", point)
                and "最终" in cited
                and not re.search("待定|待确认", cited)
            ):
                continue
            if "联系" in point and "联系" not in cited and "问问" in cited:
                continue
            if any(g not in cited for g in GROUP_NAME.findall(point)):
                continue
            # Remap explicit reference labels as well as the rendered source buttons.
            point = intelligence._without_ref_labels(
                point, {int(i) for i in refs_in_point}, "相关记录"
            )
            points.append(
                re.sub(
                    r"\[(\d+)\]",
                    lambda m, batch=batch: refs.cite(batch[int(m[1]) - 1]),
                    point,
                )
            )
    return points, list(dict.fromkeys(warnings))


async def enrich(provider, topic, draft):
    """Reuse the digest's selected evidence without renumbering its citations."""
    if provider is None or not draft["sources"]:
        return draft
    src = draft["sources"]
    refs = References({s["msg_id"]: [s] for s in src})
    for s in src:
        refs.cite(s)
    excerpts = [dict(s, body=s["excerpt"]) for s in src]
    points, warnings = await summarize(provider, topic, excerpts, refs)
    if points:
        title, rest = draft["markdown"].split("\n", 1)
        draft["markdown"] = "\n".join(
            [title, "", "## 摘录归纳", "", *("- " + p for p in points), rest]
        )
    draft["warnings"].extend(warnings)
    return draft


def counts(lines, plan, refs):
    rows = plan.rows
    if plan.bucket:
        periods = defaultdict(list)
        for r in rows:
            label = format_beijing(r["sent_at"])[: 7 if plan.bucket == "月" else 4]
            if plan.bucket == "季度":
                label += f" 年第 {(int(format_beijing(r['sent_at'])[5:7]) - 1) // 3 + 1} 季度"
            periods[label].append(r)
        lines += [
            "",
            f"## 按{plan.bucket}对比",
            "",
            "仅统计所选范围内有记录的时段，首尾时段可能不完整。",
        ]
        for label, group in periods.items():
            people = Counter(r["sender"] for r in group)
            leader, n = people.most_common(1)[0]
            lines.append(
                f"- {label}：{len(group)} 条，{len(people)} 位发言者，{leader} 发言 {n} 条 {refs.cite(group[0])}"
            )
    if plan.persons or not plan.bucket:
        people = Counter(r["sender"] for r in rows)
        first = {}
        for r in rows:
            first.setdefault(r["sender"], r)
        lines += ["", "## 发言统计", ""]
        for name, n in people.most_common(30):
            share = f"，占所选发言 {n / len(rows):.1%}" if len(people) > 1 else ""
            lines.append(f"- {name}：{n} 条{share} {refs.cite(first[name])}")
        if len(people) > 30:
            lines.append("仅列出发言量前 30 位。")


def actions(service, scope, rows, refs, lines):
    saved = service._confirmed(scope, rows)
    excluded = set()
    pending = service._pending(rows, saved, excluded=excluded)
    tasks, _, _ = open_tasks(rows, pending)
    by_id = {r["msg_id"]: r for r in rows}

    def citations(item):
        return "".join(
            refs.cite(by_id[mid]) for mid in item["evidence_ids"][-3:] if mid in by_id
        )

    if saved:
        lines += ["", "## 已确认事项", ""]
        lines.extend(confirmed_line(t, citations(t)) for t in saved)
    explicit = [
        r
        for r in rows
        if r["msg_id"] not in excluded
        and re.search("请.{0,32}(上传|提交|交到|缴费|领取)", r["body"])
        and not re.search("取消|不用|不必|无需|不要", r["body"])
        and not any(r["msg_id"] in t["evidence_ids"] for t in saved + pending)
    ]
    if tasks or explicit:
        lines += ["", "## 待核实事项", ""]
        lines.extend(refs.quote(r) for r in explicit)
        for t in tasks:
            fields = [t["title"], t.get("assignee"), t.get("location")]
            if t.get("due_at"):
                fields.append("截止 " + format_beijing(t["due_at"]))
            if re.search("冲突|取消|失效|无效", t["reason"]):
                fields.append(t["reason"])
            lines.append("- " + " · ".join(filter(None, fields)) + " " + citations(t))


def lost_pairs(lines, rows, refs):
    found = [i for i, r in enumerate(rows) if re.search("捡到|遗失|丢失", r["body"])]
    replies = [r for r in rows if re.search("找到失主|已认领|已领回|已归还", r["body"])]
    lines.append(
        f"发现或遗失描述 {len(found)} 条，找到失主或归还反馈 {len(replies)} 条。两项均为消息数。"
    )
    for i in spread(found, 5):
        lines.append(refs.quote(rows[i]))
        for reply in rows[i + 1 : i + 9]:
            if (
                re.search("捡到|丢失|遗失", reply["body"])
                or format_beijing(reply["sent_at"])[:10]
                != format_beijing(rows[i]["sent_at"])[:10]
            ):
                break
            if re.search("找到失主|已认领|已领回|已归还", reply["body"]):
                lines.append(
                    "  随后有回复：“" + reply["body"][:90] + "” " + refs.cite(reply)
                )
                break
    if not found:
        lines.extend(refs.quote(r) for r in representative(rows, 6))


def group_sections(lines, plan, refs):
    by_group = defaultdict(list)
    current = None
    for r in plan.rows:
        labels = [g for g in plan.groups if g in r["body"]]
        if labels:
            current = labels[0]
        if current and not QUESTION.search(r["body"]):
            for group in labels or [current]:
                by_group[group].append(r)
    for group in plan.groups:
        lines += ["", f"## {group} · 要求与进展", ""]
        group_rows = by_group[group]
        if not group_rows:
            lines.append("所选范围内未找到该组的明确通知。")
            continue
        lines.extend(refs.quote(r) for r in representative(group_rows, 10))


async def generate(service, scope, topic, plan, chunks):
    rows = plan.rows
    refs = References(chunks)
    lines = [
        f"# {topic}",
        "",
        f"消息范围：{format_beijing(rows[0]['sent_at'])} 至 {format_beijing(rows[-1]['sent_at'])}，共 {len(rows)} 条相关消息（含关联回复）。",
    ]
    if plan.note:
        lines.extend(["", plan.note])
    warnings = []
    if plan.kind != "stats" and not any(len(r["body"]) > 500 for r in rows):
        points, warnings = await summarize(service.provider, topic, rows, refs)
        if points:
            lines += [
                "",
                "## 摘录归纳" if len(rows) > 24 else "## 要点概览",
                "",
                *("- " + p for p in points),
            ]
    if plan.persons or plan.kind == "stats":
        counts(lines, plan, refs)
    if plan.groups:
        group_sections(lines, plan, refs)
    elif plan.keys or plan.kind == "person" or plan.note:
        if (
            plan.keys
            and not plan.persons
            and len(rows) <= 20
            and re.search("变更|调整|改期|最终|最新|日程", topic)
        ):
            change = latest_change(rows)
            if change:
                lines += ["", "## 最新变更与确认", "", refs.quote(change)]
        if plan.persons:
            lines += [
                "",
                "## 发言与职责",
                "",
                "按发言者整理。提到某项工作不代表已完成。",
            ]
        elif "失物招领" in plan.keys:
            lines += [
                "",
                "## 失物登记与认领反馈",
                "",
                "仅统计聊天中的描述，无法据此判定全部物品的归属。",
            ]
        elif re.search("会议|讨论|纪要", topic):
            lines += ["", "## 讨论事项与结论", ""]
        elif re.search("变更|变动|调整|复盘|变化|切换|搬迁|改期", topic):
            lines += ["", "## 变更时间线", ""]
        else:
            lines += ["", "## 关键记录", ""]
        if plan.kind == "person":
            for label, pattern in (
                ("主动承担", r"我来|我负责|我可以|我去|我先"),
                ("进度反馈", r"我已|改了|已经正常|完成了"),
                ("提出问题", r"反馈|谁跟进|打不开|有问题"),
            ):
                examples = [r for r in rows if re.search(pattern, r["body"])]
                if examples:
                    lines.append(
                        f"- {label}相关表述 {len(examples)} 条，例：{examples[0]['body'][:70]} "
                        + refs.cite(examples[0])
                    )
        if len(rows) > 12:
            lines.append("按时间选取代表性原文，优先展示安排、变更及进展。")
        if "失物招领" in plan.keys:
            lost_pairs(lines, rows, refs)
        else:
            lines.extend(
                refs.quote(r)
                for r in representative([r for r in rows if len(r["body"]) <= 165], 12)
            )
    details = []
    for row in rows:
        if len(row["body"]) <= 165:
            continue
        for match in re.finditer(r"[^。！？\n]+", row["body"]):
            sentence = match[0]
            if (
                re.search("分工|回执|负责|验收|凭证", topic)
                and ASSIGNMENT.search(sentence)
            ) or any(k in sentence for k in plan.keys):
                details.append((row, match))
        if not any(r is row for r, _ in details):
            details.append((row, re.search(r".+", row["body"], re.DOTALL)))
    if details:
        lines += ["", "## 分工与关键细节", ""]
        for row, match in spread(details, 40):
            sentence = match[0]
            pos = max([sentence.casefold().find(k) for k in plan.keys] or [0])
            offset = max(0, min(pos - 50, len(sentence) - 180))
            text = sentence[offset : offset + 180]
            lines.append(
                "- "
                + text
                + " "
                + refs.span(
                    row, match.start() + offset, match.start() + offset + len(text)
                )
            )
    if plan.kind != "stats":
        actions(service, scope, rows, refs, lines)
    return refs.finish(lines, warnings)
