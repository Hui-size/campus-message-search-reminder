"""可核查的摘要。默认使用确定性抽取，不依赖付费模型。"""

import re

from app.core.timefmt import format_beijing

from .suggestions import suggest


def _moment(value):
    return format_beijing(value)


_NOTICE_RE = re.compile(
    r"提交|截止|改到|改为|改成|改至|延期|推迟|取消|报名|参加|开会|缴费|交到"
)


def _last_notice(rows, suggestions):
    for row in reversed(rows):
        if _NOTICE_RE.search(row.get("body", "")):
            return row
    evidence = {
        msg_id
        for item in suggestions
        for msg_id in item.get("evidence_ids", [])
    }
    chosen = [row for row in rows if row["msg_id"] in evidence] or rows
    if not chosen:
        return None
    return chosen[-1]


def _unique(items):
    seen = set()
    result = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _summary_keywords(rows, suggestions):
    words = []
    for item in suggestions:
        words.extend([item.get("title", ""), item.get("assignee", ""), item.get("location", "")])
        if "改期" in item.get("reason", ""):
            words.append("改期")
    words.extend(row.get("sender", "") for row in rows)
    return _unique(words)


def summarize_chat(rows):
    """摘要必须覆盖末条通知，即使最后一条只是“收到”。"""
    suggestions = suggest(rows)
    first = rows[0]["sent_at"]
    last_row = rows[-1]["sent_at"]
    parts = [
        f"共 {len(rows)} 条消息（{_moment(first)} 至 {_moment(last_row)}）"
    ]
    if suggestions:
        parts.append(f"识别到 {len(suggestions)} 项待办")
        for item in suggestions:
            parts.append(
                f"{item['title']}（负责人：{item['assignee'] or '未明确'}；"
                f"地点：{item['location'] or '未明确'}；"
                f"截止：{format_beijing(item['due_at']) if item['due_at'] else '待确认'}）"
            )
    else:
        parts.append("未识别到明确待办")

    last_notice = _last_notice(rows, suggestions)
    if last_notice is not None:
        parts.append(
            f"最近通知（{last_notice['sender']}，{_moment(last_notice['sent_at'])}）："
            f"{last_notice['body']}"
        )

    key_points = [f"{item['title']}：{item['reason']}" for item in suggestions]
    if last_notice is not None:
        key_points.append(f"末条通知：{last_notice['body']}")

    return {
        "summary": "；".join(parts),
        "keywords": _summary_keywords(rows, suggestions),
        "key_points": key_points,
    }


def summarize_document(pages):
    text = "\n".join(page.get("text", "") for page in pages).strip()
    if not text:
        return {
            "summary": "未提取到可用的文档文本。",
            "keywords": [],
            "key_points": [],
        }
    keywords = _unique(
        re.findall(r"[\u4e00-\u9fa5]{2,8}|[A-Za-z][A-Za-z0-9_-]{1,}", text)
    )[:6]
    points = [
        part.strip()
        for part in re.split(r"[。！？!?；;\n]", text)
        if part.strip()
    ][:3]
    return {
        "summary": text[:200].replace("\n", " "),
        "keywords": keywords,
        "key_points": points,
    }


def summarize(items):
    """兼容旧调用：聊天行含 body，文档页含 text。"""
    if items and "body" in items[0]:
        return summarize_chat(items)
    return summarize_document(items)
