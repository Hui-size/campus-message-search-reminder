"""Markdown 报告。聊天周报分列已确认与待核实事项，并保留原消息引用。"""

from app.core.timefmt import format_beijing

from .report_digest import confirmed_line, digest
from .suggestions import suggest


def _source_label(item):
    if item["type"] == "chat":
        return (
            f"{item['source']} / {item['sender']} / "
            f"{format_beijing(item['sent_at'])} / "
            f"消息 {item['msg_id']}：{item['excerpt']}"
        )
    if item["type"] == "web":
        return f"{item['title']}（{item['url']}）：{item.get('summary', '')}"
    page = f"，第 {item['page']} 页" if item.get("page") is not None else ""
    return f"{item['source']}{page}：{item.get('excerpt', '')}"


def _render_sources(topic, sources):
    lines = [f"# {topic}", "", "## 参考资料", ""]
    if not sources:
        lines.append("未找到可引用的资料。")
    for item in sources:
        lines.append(f"- [{item['ref']}] {_source_label(item)}")
    return "\n".join(lines)


def _refs(ids, refs):
    return "".join(f"[{refs[item]}]" for item in ids if item in refs)


def _due(value):
    return format_beijing(value) if value else "待确认"


def _render_chat(topic, sources, rows, confirmed, pending):
    refs = {
        item["msg_id"]: item["ref"] for item in sources if item.get("type") == "chat"
    }
    lines = [f"# {topic}", ""]
    if rows:
        lines.append(
            f"消息范围：{format_beijing(rows[0]['sent_at'])} 至 "
            f"{format_beijing(rows[-1]['sent_at'])}，共 {len(rows)} 条消息。"
        )
        lines.append("")

    lines.extend(["## 已确认事项", ""])
    if confirmed:
        for item in confirmed:
            refs_text = _refs(item.get("evidence_ids", []), refs)
            lines.append(confirmed_line(item, refs_text))
    else:
        lines.append("本时间段未识别到已确认事项。")

    lines.extend(["", "## 待核实事项", ""])
    if pending:
        for item in pending:
            refs_text = _refs(item.get("evidence_ids", []), refs)
            lines.append(
                f"- {item['title']}（负责人：{item['assignee'] or '未明确'}；"
                f"地点：{item['location'] or '未明确'}；截止："
                f"{_due(item.get('due_at'))}）{refs_text}；{item['reason']}"
            )
    else:
        lines.append("本时间段未识别到待核实事项。")

    lines.extend(["", "## 参考来源", ""])
    for item in sources:
        lines.append(f"- [{item['ref']}] {_source_label(item)}")
    return "\n".join(lines)


def render(topic, sources, rows=None, confirmed=None, pending=None):
    if rows is not None:
        return _render_chat(
            topic,
            sources,
            rows,
            confirmed or [],
            pending or [],
        )
    return _render_sources(topic, sources)


def readable_report(record):
    """Upgrade only reproducible legacy snapshots, without rewriting stored history."""
    sources = record["sources"]
    if len(sources) <= 100 or "本时间段未识别到已确认事项。" not in record.get(
        "markdown", ""
    ):
        return record
    if not all(s["type"] == "chat" for s in sources):
        return record

    rows = [dict(s, body=s["excerpt"]) for s in sources]
    pending = suggest(rows)
    if _render_chat(record["topic"], sources, rows, [], pending) != record["markdown"]:
        return record
    return {**record, **digest(record["topic"], sources, rows, [], pending)}
