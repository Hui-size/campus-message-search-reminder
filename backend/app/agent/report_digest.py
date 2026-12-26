"""Summarize the entire selected range locally. Only cite the examples actually used."""

import re
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import quote

from app.core.timefmt import format_beijing


def download_headers(topic):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", topic).strip().rstrip(". ")
    name = re.sub(r"(?i)(?:\.md)+$", "", name).rstrip(". ") or "报告"
    if re.match(r"(?i)^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", name):
        name = "_" + name
    name = name.encode()[:240].decode("utf8", "ignore").rstrip(". ") + ".md"
    return {
        "Content-Disposition": "attachment; filename=\"report.md\"; filename*=UTF-8''"
        + quote(name, safe="")
    }


CATEGORIES = {
    "资料修订与版本管理": r"修改版|修订|改过|新版|旧版|修改|更新|更正|反馈|修复|勘误",
    "提交与审核": r"交到|提交|上交|上传|截止|审批|审核|验收",
    "讨论与会议": r"讨论|开会|会议|研讨|例会|彩排",
    "课程与考核": r"上课|课程表|作业|考试|答辩|评分|成绩|选课",
    "失物与认领": r"捡到|丢了|遗失|认领|失主",
    "活动与报名": r"报名|签到|集合|迎新|竞赛|比赛",
    "设备与场地": r"设备|投影|电脑|打印|教室|实验室|机房",
}
NOTICE = re.compile(
    r"通知|调整|取消|最终|改[至为到用]|推迟|延期|截止|开放|关闭|编号|归档|迁至|已完成|已提交|已交|通过验收"
)
REQUEST = re.compile(
    r"请|务必|必须|需要|负责|记得|别忘|尽快|麻烦|截止|改期|延期|上交|交到|提交|上传|领取|缴费|开会|参加|完成(?:后|前)|报名参加"
)
REVIEW = re.compile("取消|冲突|改期|无效|失效")
PROGRESS = re.compile(
    r"(?:已(?:经)?|刚刚?)(?:交|提交|上传|完成|发[送出])|(?:备份|任务|验收|提交)完成"
)
QUESTION = re.compile(r"[？?]|谁来|谁能|哪里|吗[。！]?$")


def actionable(item, bodies):
    # Never discard a dated task or a change that may affect a saved reminder.
    if item.get("due_at") or REVIEW.search(item["reason"]):
        return True
    for mid in item["evidence_ids"]:
        body = bodies.get(mid, "")
        if (
            QUESTION.search(body)
            or re.search("捡到|不用提交|不必交", body)
            or PROGRESS.search(body)
        ):
            continue
        if REQUEST.search(body) or (
            item.get("assignee") and re.search("报名|签到|集合|准备|复查", body)
        ):
            return True
    return False


def confirmed_line(item, refs):
    status = {"pending": "待处理", "completed": "已完成", "cancelled": "已取消"}.get(
        item.get("status"), item.get("status", "已确认")
    )
    due = format_beijing(item["due_at"]) if item.get("due_at") else "待确认"
    return (
        f"- {item.get('title', '未命名事项')}（负责人：{item.get('assignee') or '未明确'}；地点："
        f"{item.get('location') or '未明确'}；截止：{due}；状态：{status}）{refs}"
    )


def open_tasks(rows, pending):
    bodies = {r["msg_id"]: r["body"] for r in rows}
    tasks = []
    resolved = set()
    updates = [
        row
        for row in rows
        if PROGRESS.search(row["body"]) and not QUESTION.search(row["body"])
    ]
    position = {r["msg_id"]: i for i, r in enumerate(rows)}
    by_owner = Counter(
        item.get("assignee") for item in pending if re.search("交|上传", item["title"])
    )
    for item in pending:
        if not actionable(item, bodies):
            continue
        # Do not attach a later, unrelated venue to an earlier submission.
        # Progress is a quote, never an automatic change to the user's tasks.
        task_ids = item["evidence_ids"]
        progress = [
            mid
            for mid in task_ids
            if PROGRESS.search(bodies.get(mid, ""))
            and not QUESTION.search(bodies[mid])
            and not re.search("请|仍需|还需|务必|重新|但|不合格", bodies[mid])
        ]
        owner = item.get("assignee")
        if owner and by_owner[owner] == 1 and re.search("交|上传", item["title"]):
            first = rows[position[task_ids[0]]]
            for update in updates:
                body = update["body"]
                elapsed = datetime.fromisoformat(
                    update["sent_at"]
                ) - datetime.fromisoformat(first["sent_at"])
                if (
                    update["sender"] == first["sender"]
                    and not re.search("请|重新|仍需|还需|但|不合格", body)
                    and timedelta() < elapsed <= timedelta(days=7)
                    and re.search(
                        re.escape(owner)
                        + r"(?:的)?(?:报告|作业|材料|文件)?(?:已|刚)(?:经)?(?:交|提交|上传)",
                        body,
                    )
                    and all(
                        token in item["title"]
                        for token in re.findall("报告|作业|材料|文件", body)
                    )
                ):
                    progress.append(update["msg_id"])
        if progress and not re.search("冲突|取消|失效|无效", item["reason"]):
            last = max(position[mid] for mid in progress)
            if not any(
                position[mid] > last
                and (
                    REQUEST.search(bodies[mid])
                    or re.search("改到|推迟|延期", bodies[mid])
                )
                for mid in task_ids
            ):
                resolved.add(rows[last]["msg_id"])
                continue
        tasks.append(item)
    return tasks, updates, resolved


def digest(topic, sources, rows, confirmed, pending, *, excluded=()):
    by_id = {s["msg_id"]: s for s in sources}
    bodies = {row["msg_id"]: row["body"] for row in rows}
    selected = {}

    def cite(ids, limit=3):
        result = ""
        for mid in list(dict.fromkeys(ids))[-limit:]:
            if mid in by_id:
                source = selected.setdefault(
                    mid, dict(by_id[mid], ref=len(selected) + 1)
                )
                result += f"[{source['ref']}]"
        return result

    def example(row):
        body = " ".join(row["body"].split())
        excerpt = body[:110] + ("…" if len(body) > 110 else "")
        return f"{format_beijing(row['sent_at'])} · {row['sender']}：{excerpt} " + cite(
            [row["msg_id"]]
        )

    months = Counter(format_beijing(r["sent_at"])[:7] for r in rows)
    people = Counter(r["sender"] for r in rows)
    month, count = months.most_common(1)[0]
    lines = [
        f"# {topic}",
        "",
        f"消息范围：{format_beijing(rows[0]['sent_at'])} 至 {format_beijing(rows[-1]['sent_at'])}，共 {len(rows)} 条消息。",
        "",
        "## 交流概况",
        "",
        f"共 {len(people)} 位发言者，覆盖 {len(months)} 个有记录的月份。{month} 消息最多，共 {count} 条。",
        "发言较多的成员有"
        + "、".join(f"{n}（{k} 条）" for n, k in people.most_common(3))
        + "。",
    ]
    focus = re.sub(
        r"^(关于|有关)|[的年月度周日一二三四五六七八九十百千万\d条]*(?:群聊|聊天|消息|记录|工作|情况|汇总|总结|报告|简报|回顾|分析|进展|周报|月报|年报)+$",
        "",
        topic,
    ).strip()
    matches = [r for r in rows if len(focus) >= 2 and focus in r["body"]]
    if matches:
        lines.extend(
            ["", "## 主题摘录", "", f"有 {len(matches)} 条消息直接提到“{focus}”。"]
        )
        lines.extend("- " + example(r) for r in matches[-3:])
    categories = []
    for label, pattern in CATEGORIES.items():
        hits = [r for r in rows if re.search(pattern, r["body"])]
        if hits:
            categories.append((label, hits))
    if categories:
        lines.extend(
            ["", "## 主要讨论", "", "按关键词统计，同一条消息可涉及多个话题。"]
        )
        for label, hits in sorted(categories, key=lambda pair: -len(pair[1]))[:5]:
            sample = next((r for r in hits if 12 <= len(r["body"]) <= 60), hits[0])
            snippet = " ".join(sample["body"].split())
            lines.append(
                f"- {label}（{len(hits)} 条） · “{snippet[:60]}{'…' if len(snippet) > 60 else ''}” "
                + cite([sample["msg_id"]])
            )
    notices = [
        r
        for r in rows
        if NOTICE.search(r["body"])
        and not PROGRESS.search(r["body"])
        and not QUESTION.search(r["body"])
    ]
    candidates = notices or rows
    unique = {r["body"]: r for r in candidates if len(r["body"].strip()) >= 6}
    ordered = sorted(unique.values(), key=lambda r: r["sent_at"])
    if ordered:
        lines.extend(["", "## 重要通知摘录" if notices else "## 分时段摘录", ""])
        indices = sorted({round(i * (len(ordered) - 1) / 5) for i in range(6)})
        lines.extend("- " + example(ordered[i]) for i in indices)
    if confirmed:
        lines.extend(["", "## 已确认事项", ""])
        for item in confirmed:
            lines.append(confirmed_line(item, cite(item["evidence_ids"])))
    tasks, updates, resolved = open_tasks(rows, pending)
    known = {mid for item in [*confirmed, *pending] for mid in item["evidence_ids"]}
    known.update(excluded)
    requests = [
        r
        for r in rows
        if r["msg_id"] not in known
        and re.search(
            r"(?:请|务必|必须|记得).{0,40}(?:上传|提交|报名|参加|领取|复查|交到)",
            r["body"],
        )
        and not QUESTION.search(r["body"])
        and not re.search("取消|无需|不用|不必|不要", r["body"])
    ]
    requests = list({(r["sender"], r["body"]): r for r in requests}.values())
    if updates:
        lines.extend(["", "## 进展反馈", ""])
        recent_ids = {row["msg_id"] for row in updates[-4:]}
        lines.extend(
            "- " + example(row)
            for row in updates
            if row["msg_id"] in resolved | recent_ids
        )
    if tasks or requests:
        lines.extend(
            [
                "",
                "## 待核实事项",
                "",
                "以下要求来自所选时段的消息，请结合后续进展核对。",
            ]
        )
        for item in tasks:
            fields = [item[k] for k in ("assignee", "location") if item.get(k)]
            if item.get("due_at"):
                fields.append("截止 " + format_beijing(item["due_at"]))
            if REVIEW.search(item["reason"]):
                fields.append(item["reason"])
            title = item["title"]
            if not item.get("due_at") and not REVIEW.search(item["reason"]):
                clause = next(
                    (
                        part
                        for part in re.split(
                            r"[。；\n]", bodies[item["evidence_ids"][0]]
                        )
                        if title in part and REQUEST.search(part)
                    ),
                    None,
                )
                if clause and len(clause) <= 100:
                    title = clause
            lines.append(
                "- " + " · ".join([title, *fields]) + " " + cite(item["evidence_ids"])
            )
        lines.extend("- " + example(row) for row in requests)
    if not selected:
        lines.extend(["", "## 消息摘录", "", example(rows[-1])])
    if selected:
        lines.extend(["", "## 参考来源", ""])
        for s in selected.values():
            text = " ".join(s["excerpt"].split())
            lines.append(
                f"- [{s['ref']}] {s['source']} / {s['sender']} / {format_beijing(s['sent_at'])}：{text}"
            )
    return {
        "markdown": "\n".join(lines),
        "sources": list(selected.values()),
        "warnings": [],
    }
