"""Read-only chat tools. Only the reminder API can commit a reviewed suggestion."""
import asyncio
import re
from datetime import datetime, timedelta

from app.contracts import ContractError
from app.core.timefmt import BEIJING, format_beijing, parse_time
from . import analysis, intelligence

_TASK = re.compile(
    r"有(?:哪些|什么|几项).{0,8}(?:任务|作业|待办|要做|要交|事项)"
    r"|(?:整理|生成|列出|提取|汇总|查看|看看|添加|创建|安排|转成).{0,18}(?:任务|作业|待办|提醒)"
    r"|哪些.{0,8}(?:截止|到期|临近|逾期)|要做什么|任务清单|待办清单|有什么要做"
    r"|(?:任务|作业|待办)(?:有哪|都有|是什么|有哪些)|(?:今天|明天)要交什么"
)
_SUMMARY = re.compile(
    r"(?:^|请|帮我|一下|[，,。 ])(?:总结|概括|归纳)|(?:聊天|群聊|生成|会话)摘要"
    r"|(?:说|聊|讨论|发生)了什么"
    r"|(?:有哪些|有什么|汇总|梳理).{0,6}(?:通知|消息|重点|安排)"
)
_DUE = re.compile(r"(今天|明天)(?:要交|截止|到期)|(?:哪些|有什么).{0,6}(?:快到|即将|临近|快要|快截止)")


def message_window(question, now):
    """Resolve message dates only. Deadlines are checked separately."""
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week = day - timedelta(days=day.weekday())
    for word, start, days in (
        ("昨天", day - timedelta(days=1), 1), ("今天", day, 1),
        ("上周", week - timedelta(days=7), 7), ("本周", week, 7),
        ("这周", week, 7), ("最近七天", day - timedelta(days=6), 7),
        ("近7天", day - timedelta(days=6), 7),
    ):
        if re.search(word + r"(?![^，。？,]{0,5}(?:截止|到期|要交))", question):
            return start, start + timedelta(days=days)
    return None


def describe(item, refs, now):
    due = parse_time(item.get("due_at"))
    status = {"completed": "已完成", "cancelled": "已取消", "pending": "已确认"}.get(
        item.get("status"), "待核对"
    )
    if due and status in ("已确认", "待核对"):
        if due < now:
            status += " · 已逾期"
        elif due <= now + timedelta(hours=24):
            status += " · 24 小时内截止"
    citations = "".join(f"[{refs[mid]}]" for mid in item["evidence_ids"] if mid in refs)
    deadline = format_beijing(due) if due else "待确认"
    who = " · " + item["assignee"] if item.get("assignee") else ""
    return f"{status}｜{item['title']}{who} · 截止 {deadline} {citations}"


async def plan_turn(agent, reader, scope, question, filters):
    tasks = bool(_TASK.search(question) or _DUE.search(question))
    summary = bool(_SUMMARY.search(question))
    if not filters or not (tasks or summary):
        return None

    def reply(text, sources=None, actions=None):
        return text, {"sources": sources or [], "warnings": []}, actions or {}

    now = datetime.now(BEIJING)
    window = message_window(question, now)
    rows = await asyncio.to_thread(reader.select, scope, filters)
    if window:
        rows = [r for r in rows if window[0] <= parse_time(r["sent_at"]) < window[1]]
    teachers = {r["sender"] for r in rows if r["sender"].endswith("老师")}
    if "老师" in question:
        named = {name for name in teachers if name in question}
        prefix = question.split("老师", 1)[0]
        if not named and prefix and not prefix.endswith(
            ("今天", "昨天", "最近", "本周", "上周", "这周", "请问", "看看", "总结", "群里", "群", "的")
        ):
            return reply("请核对老师姓名，或在筛选条件中指定发送人。")
        if len(named or teachers) > 1:
            return reply("当前范围有多位老师，请在筛选条件中指定发送人。")
        rows = [r for r in rows if r["sender"] in (named or teachers)]
    if not rows:
        return reply("所选范围内没有消息，请检查群聊、发送人和发送时间。")
    if len(rows) > 100:
        return reply(f"范围内有 {len(rows)} 条消息，请按发送时间或发送人缩小到 100 条以内再整理。")
    sources = await asyncio.to_thread(agent._chat_sources, scope, filters, rows)
    refs = {s["msg_id"]: s["ref"] for s in sources}
    if len(refs) != len(rows):
        return reply("部分消息尚未完成索引，请稍后再试。")
    reading = await intelligence.read(agent.provider, rows, "聊天摘要" if summary else "待办")
    if await asyncio.to_thread(agent._chat_sources, scope, filters, rows) != sources:
        raise ContractError("NO_EVIDENCE", "消息范围已变化，请重新提问")
    lines = [reading.warning] if reading.warning else []
    actions = {}
    if summary:
        lines.extend(reading.points)
        lines.append(analysis.summarize_chat(rows, hints=reading.hints)["summary"])
    if tasks:
        confirmed = await asyncio.to_thread(agent._confirmed, scope, rows)
        pending = agent._pending(rows, confirmed, reading.hints)
        drafts = []
        lines.append(f"按 {len(rows)} 条消息整理 · 北京时间 · 仅含关联原消息的待办")
        items = confirmed + pending
        deadline = _DUE.search(question)
        if deadline:
            day = deadline.group(1)
            start = now if not day else now.replace(hour=0, minute=0, second=0, microsecond=0)
            if day == "明天":
                start += timedelta(days=1)
            end = start + timedelta(days=1)

            def in_window(item):
                due = parse_time(item.get("due_at"))
                return item.get("status", "pending") == "pending" and due and start <= due < end

            due_items = [item for item in items if in_window(item)]
            lines.append(f"{day or '未来 24 小时内'}到期：{len(due_items)} 项（含未确认建议）")
            if not re.search(r"整理|提取|列出|有哪些任务|所有|全部", question):
                items = due_items
        if "逾期" in question and not deadline:
            items = [
                item for item in items
                if item.get("status", "pending") == "pending" and item.get("due_at")
                and parse_time(item["due_at"]) < now
            ]
            lines.append(f"已逾期：{len(items)} 项（含未确认建议）")
        for item in items:
            lines.append(describe(item, refs, now))
            if "needs_review" in item:
                drafts.append(item)
            elif "status" not in item:
                lines.append(item["reason"])
        if not confirmed and not pending:
            lines.append("未识别到明确任务，请核对原消息。")
        if drafts:
            ids = {mid for d in drafts for mid in d["evidence_ids"]}
            actions = dict(suggestions=drafts, rows=[r for r in rows if r["msg_id"] in ids])
            lines.append(f"有 {len(drafts)} 项建议可逐项核对，确认前不会写入待办。")
    text, evidence, actions = reply("\n".join(lines), sources, actions)
    if window or len(filters) > 1 or "老师" in question:
        evidence["warnings"].append("仅依据当前筛选范围，范围外可能另有变更。")
    return text, evidence, actions
