"""从聊天消息中提取待办建议，不写入、不修改任何正式待办。"""

from datetime import date, datetime, timedelta, timezone

import re

TZ = timezone(timedelta(hours=8))

_WEEKDAYS = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
_GROUP_RE = re.compile(
    r"(蓝组|红组|黄组|绿组|橙组|紫组|第[一二三四五六七八九十\d]+组|[A-Za-z0-9]+组|全体)"
)
_ABS_DATE_RE = re.compile(
    r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日(?:\s*(\d{1,2})\s*[:：]\s*(\d{2}))?"
)
_ISO_DATE_RE = re.compile(
    r"(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})"
    r"(?:\s+(\d{1,2})\s*[:：]\s*(\d{2}))?"
)
# “下周五”由“下周”+“五”组成，不能先吃掉“周”再要求第二个“周”。
_WEEK_RE = re.compile(
    r"(?:(?P<week>本周|这周|下周)\s*|(?P<prefix>本|这|下)?\s*(?:周|星期)\s*)"
    r"(?P<day>[一二三四五六日天])"
    r"(?:\s*(?P<hour>\d{1,2})\s*[:：]\s*(?P<minute>\d{2}))?"
)
_REL_DAY_RE = re.compile(
    r"(今天|明天|后天)(?:\s*(\d{1,2})\s*[:：]\s*(\d{2}))?"
)
_BARE_TIME_RE = re.compile(r"(?<!\d)(\d{1,2})\s*[:：]\s*(\d{2})(?!\d)")
_ACTION_RE = re.compile(
    r"提交|上交|交到|交至|报名|参加|开会|缴费|完成|准备|截止|"
    r"改到|改为|改成|改至|再次改|延期|推迟|取消|不用交|不必交|作废|不交了"
)
_RESCHEDULE_RE = re.compile(r"改到|改为|改成|改至|再次改|延期|推迟")
_CANCEL_RE = re.compile(r"取消|不用交|不必交|作废|不交了|不用提交")
_VAGUE_RE = re.compile(r"待定|另行通知|再通知|未定|不确定|下周")
_NOTE_RE = re.compile(r"方式不变|不变|同上|照旧")


def _parse_sent(value):
    sent = datetime.fromisoformat(value)
    if sent.tzinfo is None:
        sent = sent.replace(tzinfo=TZ)
    return sent.astimezone(TZ)


def _with_time(day, hour, minute, tz):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)


def _absolute_day(sent, month, day):
    result = date(sent.year, month, day)
    if result < sent.date() and (sent.date() - result).days > 180:
        result = date(sent.year + 1, month, day)
    return result


def _weekday_day(sent, prefix, weekday):
    monday = sent.date() - timedelta(days=sent.weekday())
    if prefix in ("本周", "这周"):
        return monday + timedelta(days=weekday)
    if prefix == "下周":
        return monday + timedelta(days=7 + weekday)
    return sent.date() + timedelta(days=(weekday - sent.weekday()) % 7)


def _valid_time(hour, minute):
    return 0 <= hour <= 23 and 0 <= minute <= 59


def _extract_due(body, sent):
    """返回 (最后一个明确截止时间, 是否出现无效日期或时刻)。"""
    candidates = []
    invalid = False
    covered = []

    def add(day_value, hour, minute, position):
        nonlocal invalid
        if not _valid_time(hour, minute):
            invalid = True
            return
        candidates.append(
            (position, _with_time(day_value, hour, minute, sent.tzinfo))
        )

    for match in _ABS_DATE_RE.finditer(body):
        covered.append(match.span())
        month, day = int(match.group(1)), int(match.group(2))
        try:
            day_value = _absolute_day(sent, month, day)
        except (ValueError, OverflowError):
            invalid = True
            continue
        if match.group(3) is None:
            continue
        add(day_value, int(match.group(3)), int(match.group(4)), match.start())

    for match in _ISO_DATE_RE.finditer(body):
        covered.append(match.span())
        try:
            day_value = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except (ValueError, OverflowError):
            invalid = True
            continue
        if match.group(4) is None:
            continue
        add(day_value, int(match.group(4)), int(match.group(5)), match.start())

    for match in _WEEK_RE.finditer(body):
        covered.append(match.span())
        weekday = _WEEKDAYS[match.group("day")]
        prefix = match.group("week")
        if prefix is None:
            single = match.group("prefix")
            prefix = "本周" if single in ("本", "这") else "下周" if single == "下" else None
        day_value = _weekday_day(sent, prefix, weekday)
        if match.group("hour") is None:
            continue
        add(
            day_value,
            int(match.group("hour")),
            int(match.group("minute")),
            match.start(),
        )

    for match in _REL_DAY_RE.finditer(body):
        covered.append(match.span())
        offset = {"今天": 0, "明天": 1, "后天": 2}[match.group(1)]
        day_value = sent.date() + timedelta(days=offset)
        if match.group(2) is None:
            continue
        add(day_value, int(match.group(2)), int(match.group(3)), match.start())

    # 单独的 25:00 也要识别为无效，而不是悄悄当作没有时间。
    for match in _BARE_TIME_RE.finditer(body):
        if any(start <= match.start() < end for start, end in covered):
            continue
        if not _valid_time(int(match.group(1)), int(match.group(2))):
            invalid = True

    if invalid:
        return None, True
    if not candidates:
        return None, False
    return max(candidates, key=lambda item: item[0])[1], False


def _extract_assignee(body):
    match = _GROUP_RE.search(body)
    return match.group(1) if match else ""


def _topic(body):
    if "答辩" in body:
        return "答辩"
    if "实验报告" in body:
        return "实验报告"
    if "项目报告" in body:
        return "项目报告"
    if "报告" in body:
        return "报告"
    if "实验" in body:
        return "实验"
    if "作业" in body:
        return "作业"
    if "考试" in body:
        return "考试"
    if "会议" in body or "开会" in body:
        return "会议"
    if "缴费" in body:
        return "缴费"
    return ""


def _title(body):
    if "答辩" in body:
        if "报名" in body:
            return "报名答辩"
        if "参加" in body:
            return "参加答辩"
        return "答辩"
    if "实验报告" in body:
        return "提交实验报告"
    if "项目报告" in body or "报告" in body:
        return "提交项目报告"
    if "实验" in body:
        return "提交实验"
    if "作业" in body:
        return "提交作业"
    if "考试" in body:
        return "参加考试"
    if "会议" in body or "开会" in body:
        return "参加会议"
    if "缴费" in body:
        return "完成缴费"
    return body.strip("。！! ")[:40] or "待办"


def _location(body):
    patterns = (
        r"(?:交到|提交到|交至|提交至)\s*([\u4e00-\u9fa5A-Za-z0-9]{2,12})",
        r"(?:提交|上交|交)[^，。；,;]{0,20}?到\s*([\u4e00-\u9fa5A-Za-z0-9]{2,12})",
        r"(?:地点|平台|渠道)[：:]\s*([\u4e00-\u9fa5A-Za-z0-9]{2,12})",
    )
    for pattern in patterns:
        match = re.search(pattern, body)
        if match:
            value = match.group(1)
            if value not in ("今天", "明天", "后天", "下周"):
                return value
    return ""


class _Task:
    def __init__(self, title, assignee, topic, due, evidence_id, sender=""):
        self.title = title
        self.assignee = assignee
        self.topic = topic
        self.location = ""
        self.due = due
        self.original_due = due
        self.old_due = None
        self.cleared_due = None
        self.update_sent = None
        self.evidence_ids = [evidence_id]
        self.cancelled = False
        self.has_vague_time = due is None
        self.invalid_time = False
        self.is_update = False
        self.ambiguous = False
        self.sender = sender


def _find_task(tasks, by_key, assignee, topic):
    if topic and topic != "报告":
        task = by_key.get((assignee, topic))
        if task is not None:
            return task, False
        candidates = [
            item
            for item in tasks
            if item.topic == topic and (not assignee or item.assignee == assignee)
        ]
        if len(candidates) == 1:
            return candidates[0], False
        return None, False
    if topic == "报告":
        candidates = [
            item
            for item in tasks
            if item.topic in ("项目报告", "实验报告", "报告")
            and (not assignee or item.assignee == assignee)
        ]
        if len(candidates) == 1:
            return candidates[0], False
        if len(candidates) > 1:
            return None, True
        return None, False
    if assignee:
        candidates = [item for item in tasks if item.assignee == assignee]
        if len(candidates) == 1:
            return candidates[0], False
        if len(candidates) > 1:
            return None, True
    return None, False


def _fmt(value):
    return f"{value.month} 月 {value.day} 日 {value.strftime('%H:%M')}"


def _reason(task):
    parts = []
    if not task.assignee:
        parts.append("负责人未明确")
    if task.ambiguous:
        parts.append("同一组存在多个报告，无法自动判断对应事项，请核对")
    if task.due is None:
        if task.invalid_time and task.cleared_due is not None:
            parts.append(
                f"原截止时间 {_fmt(task.cleared_due)} 已失效；新通知中的日期或时刻无效，"
                "请核对后填写"
            )
        elif task.invalid_time:
            parts.append("通知中的日期或时刻无效，无法计算截止时间，请核对后填写")
        elif task.cleared_due is not None:
            parts.append(
                f"原截止时间 {_fmt(task.cleared_due)} 已失效；"
                "后续通知未给出新的明确时间，请核对后填写"
            )
        elif task.has_vague_time:
            parts.append(
                "通知中的时间不明确，未给出具体日期和时刻，无法计算截止时间，请向老师确认"
            )
        else:
            parts.append("未找到明确的截止时间，请核对后填写")
    elif task.old_due is not None:
        if task.original_due is not None and task.original_due != task.old_due:
            original = f"原通知为 {_fmt(task.original_due)}，前一次截止为 {_fmt(task.old_due)}"
        else:
            original = f"原通知为 {_fmt(task.original_due or task.old_due)}"
        when = (
            f"{task.update_sent.month} 月 {task.update_sent.day} 日"
            if task.update_sent is not None
            else "后续"
        )
        parts.append(
            f"{original}；{when}的通知改期至 {_fmt(task.due)}，"
            "该改期尚未经确认，请核对后采纳"
        )
    elif task.is_update:
        parts.append("收到改期通知，但未同时选中原通知，请核对原截止时间后再确认")
    else:
        parts.append("请核对任务归属并选择提醒时间")
    return "；".join(parts)


def _order_key(item):
    try:
        moment = _parse_sent(item["sent_at"])
    except (KeyError, TypeError, ValueError):
        moment = datetime.max.replace(tzinfo=TZ)
    return (
        moment,
        item.get("seq", 0),
        item.get("doc_id", ""),
        item.get("msg_id", ""),
    )


def suggest(rows):
    """rows 是已经授权的 ChatMessage 列表，只返回建议，不写库。"""
    ordered = sorted(rows, key=_order_key)
    tasks = []
    by_key = {}

    for row in ordered:
        body = row.get("body", "").strip()
        if not body or body.endswith(("？", "?")):
            continue

        sent = _parse_sent(row["sent_at"])
        assignee = _extract_assignee(body)
        topic = _topic(body)
        due, invalid = _extract_due(body, sent)
        location = _location(body)
        action = bool(_ACTION_RE.search(body))
        if not action and not location:
            continue

        is_update = bool(_RESCHEDULE_RE.search(body))
        is_cancel = bool(_CANCEL_RE.search(body))
        is_note = bool(_NOTE_RE.search(body))
        msg_id = row["msg_id"]
        sender = row.get("sender", "")

        task, ambiguous = _find_task(tasks, by_key, assignee, topic)
        if task is None and not topic and not assignee:
            if len(tasks) == 1:
                task = tasks[0]
            else:
                matches = [item for item in tasks if item.sender == sender]
                if len(matches) == 1:
                    task = matches[0]

        if is_cancel:
            if task is not None:
                task.cancelled = True
                task.evidence_ids.append(msg_id)
            continue

        if is_note and not is_update and not location:
            if task is not None:
                task.evidence_ids.append(msg_id)
            continue

        has_task_intent = action and (
            bool(topic) or bool(assignee) or due is not None or invalid or "请" in body
        )
        is_detail = not is_update and not has_task_intent and bool(location)
        if is_detail:
            target = task
            if target is None and tasks:
                sender_matches = [item for item in tasks if item.sender == sender]
                if len(sender_matches) == 1:
                    target = sender_matches[0]
                elif len(tasks) == 1:
                    target = tasks[0]
            if target is not None:
                if location and not target.location:
                    target.location = location
                target.evidence_ids.append(msg_id)
            continue

        if task is None and ambiguous:
            title = f"{topic}改期（待核对）" if is_update else f"{topic}（待核对）"
            task = _Task(title, assignee, topic, due, msg_id, sender)
            task.ambiguous = True
            task.is_update = is_update
            task.invalid_time = invalid
            task.has_vague_time = due is None and bool(_VAGUE_RE.search(body))
            if location:
                task.location = location
            tasks.append(task)
            continue

        if is_update:
            if task is None:
                task = _Task(_title(body), assignee, topic, due, msg_id, sender)
                task.is_update = True
                task.invalid_time = invalid
                task.has_vague_time = due is None and (
                    bool(_VAGUE_RE.search(body)) or invalid
                )
                if location:
                    task.location = location
                tasks.append(task)
                if topic:
                    by_key[(assignee, topic)] = task
            else:
                if due is not None:
                    task.old_due = task.due
                    task.due = due
                    task.update_sent = sent
                    task.invalid_time = False
                    task.has_vague_time = False
                    task.cleared_due = None
                else:
                    if task.due is not None:
                        task.cleared_due = task.due
                    task.due = None
                    task.invalid_time = invalid
                    task.has_vague_time = not invalid
                    task.update_sent = sent
                if location and not task.location:
                    task.location = location
                task.is_update = True
                task.evidence_ids.append(msg_id)
            continue

        if task is None:
            task = _Task(_title(body), assignee, topic, due, msg_id, sender)
            task.invalid_time = invalid
            task.has_vague_time = due is None and bool(_VAGUE_RE.search(body))
            if location:
                task.location = location
            tasks.append(task)
            if topic:
                by_key[(assignee, topic)] = task
        else:
            if due is not None:
                task.old_due = task.due
                task.due = due
                task.update_sent = sent
                task.invalid_time = False
            if location and not task.location:
                task.location = location
            task.evidence_ids.append(msg_id)

    result = []
    for task in tasks:
        if task.cancelled:
            continue
        result.append(
            {
                "title": task.title,
                "assignee": task.assignee,
                "location": task.location,
                "due_at": task.due.isoformat() if task.due is not None else None,
                "remind_at": None,
                "needs_review": True,
                "reason": _reason(task),
                "evidence_ids": task.evidence_ids,
            }
        )
    return result
