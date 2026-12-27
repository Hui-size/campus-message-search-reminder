"""从聊天消息中提取待办建议，不写入、不修改任何正式待办。"""

from datetime import date, datetime, timedelta, timezone

import re

from .grounding import blocked_request, requests
from . import notices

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
    r"提交|上交|交到|交至|报名|参加|开会|缴费|完成|准备|截止|领取|签到|集合|"
    r"改到|改为|改成|改至|再次改|延期|推迟|取消|不用交|不必交|作废|不交了"
)
_RESCHEDULE_RE = re.compile(r"改到|改为|改成|改至|再次改|延期|推迟|延后至|延后到|提前至|提前到|调整为|调整至|延至|改期|顺延|更正为|调整到|变更为|变更至|改在")
_CANCEL_RE = re.compile(r"取消|撤销|不用交|不必交|作废|不交了|(?:不用|无需|不必|不再)(?:提交|参加|上传|发送|上交|举办|举行)")
_CHANNEL_CHANGE = re.compile(r"(?:地点|平台|渠道|提交方式|交付方式)\s*(?:改为|改成|调整为|改到|改至|更正为)\s*([\w-]{2,40})")
_VAGUE_RE = re.compile(r"待定|另行通知|再通知|未定|不确定|下周")
_DEFER_SUBMISSION = re.compile(r"下周\s*再(?:提)?交(?=$|[，,。；;！!\s]|到|至|作业|报告|项目|实验)")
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


_CLOCK = re.compile(
    r"(?<!\d)(凌晨|早上|上午|中午|下午|傍晚|晚上)?\s*"
    r"(\d{1,2}|[零一二两三四五六七八九十]{1,3})\s*"
    r"(?:[点时](半|整|\d{1,2}分?|[零一二两三四五六七八九十]{1,3}分)?|[:：](\d{2}))(?!\d)"
)


def _number(number):
    if number.isdigit():
        return int(number)
    digits = "零一二三四五六七八九"
    number = number.replace("两", "二").lstrip("零") or "零"
    if "十" in number:
        tens, units = number.split("十", 1)
        return digits.index(tens or "一") * 10 + digits.index(units or "零")
    if len(number) != 1:
        raise ValueError("invalid clock")
    return digits.index(number)


def _clock(match):
    period, number, spoken, minutes = match.groups()
    hour = _number(number)
    minute = 30 if spoken == "半" else _number(minutes or (spoken or "").rstrip("分整") or "0")
    if period in ("下午", "晚上", "傍晚") and 1 <= hour < 12:
        hour += 12
    elif period == "中午" and 1 <= hour <= 3:
        hour += 12
    elif period == "凌晨" and hour == 12:
        hour = 0
    elif period in ("上午", "早上", "凌晨") and hour > 12:
        hour = 99
    return f" {hour:02d}:{minute:02d}"


def _extract_due(body, sent):
    """返回 (最后一个明确截止时间, 是否出现无效日期或时刻)。"""
    body = re.sub(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})[日号]", r"\1-\2-\3 ", body)
    body = re.sub(r"(\d{1,2})\s*月\s*(\d{1,2})号", r"\1月\2日", body)
    body = re.sub(r"(今|明|后)(早|晚)", lambda m: m[1] + "天" + m[2] + "上", body)
    body = re.sub(r"((?:周|星期)[一二三四五六日天])(?=[一二两三四五六七八九十])", r"\1 ", body)
    try:
        body = _CLOCK.sub(_clock, body)
    except ValueError:
        return None, True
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
        try:
            day_value = _weekday_day(sent, prefix, weekday)
        except OverflowError:
            return None, True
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
        try:
            day_value = sent.date() + timedelta(days=offset)
        except OverflowError:
            return None, True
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
    if len(set(_BARE_TIME_RE.findall(body))) > 1 and not _RESCHEDULE_RE.search(body):
        return None, False
    if len({value for _, value in candidates}) > 1 and not _RESCHEDULE_RE.search(body):
        return None, False
    if not candidates:
        return None, False
    return max(candidates, key=lambda item: item[0])[1], False


def _extract_assignee(body):
    match = _GROUP_RE.search(body)
    return match.group(1) if match else ""


def _topic(body):
    if "教材" in body:
        return "教材"
    if "答辩" in body:
        return "答辩"
    if "实验报告" in body:
        return "实验报告"
    if "项目报告" in body:
        return "项目报告"
    if "报告" in body:
        return "报告"
    if re.search(r"实验(?!楼|室|中心|基地|大楼)", body):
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


_REVIEW_VERB = re.compile(r"核对|核实|检查|整理|修改|确认|汇总|保留|归档|补充|校对")
_REQUEST = re.compile(r"请|麻烦|务必|需要|记得|别忘了|必须|负责")
_NON_REQUEST = re.compile(
    r"(?:已经|已|无需|无须|不用|不必|不要|勿|不需要|禁止|别|不再|不需|不允许|不想|是否|有没有)"
    r"(?:再|重新|完成|进行|继续|大家|你们|你|请|先|做过|经|还|做|要|去|\s)*$"
)


def _review_request(body):
    """Return a requested action and flag status replies that must not become tasks."""
    blocked = False
    for clause in re.split(r"[，,。；;！!\n]", body):
        clause = clause.strip()
        for verb in _REVIEW_VERB.finditer(clause):
            before, after = clause[:verb.start()].strip(), clause[verb.end():].strip()
            if (_NON_REQUEST.search(before)
                    or re.match(r"^(?:完毕|好了|过了|完成|过$|了|好啦|完了)", after)
                    or re.search(r"(?:已经|已|无需|不用|不必|不需要|不要).{0,12}$", before)
                    and not re.search(r"请(?!勿).{0,8}$", before)):
                blocked = True
                continue
            if not _REQUEST.search(before) and (before or not after or after.startswith(("：", ":"))):
                continue
            # In “第 0423 号的备注请保留” the object precedes the request.
            if not after:
                obj = re.sub(r"(?:请|麻烦|务必|需要|记得|必须)+$", "", before).strip()
                if not obj or obj in ("大家", "各位", "你", "你们"):
                    continue
            else:
                obj = re.sub(r"^(?:一下|一遍)", "", after)
                if not obj or obj in ("时", "后", "中") or obj.startswith(("时需要", "后再", "工作已")):
                    continue
            return (verb.group() + obj)[:80], False
    return "", blocked


def _title(body):
    if "领取" in body and "教材" in body:
        return "领取教材"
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
    if re.search(r"实验(?!楼|室|中心|基地|大楼)", body):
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
        r"(?:地点|平台|渠道)(?:为|是|[：:])\s*([\u4e00-\u9fa5A-Za-z0-9]{2,12})",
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
        self.conflict = False


def _find_task(tasks, by_key, assignee, topic):
    if topic and topic != "报告":
        task = by_key.get((assignee, topic))
        if task is not None:
            return task, False
        candidates = [
            item
            for item in tasks
            if not item.cancelled and item.topic == topic and (not assignee or item.assignee == assignee)
        ]
        if len(candidates) == 1:
            return candidates[0], False
        return None, len(candidates) > 1
    if topic == "报告":
        candidates = [
            item
            for item in tasks
            if not item.cancelled and item.topic in ("项目报告", "实验报告", "报告")
            and (not assignee or item.assignee == assignee)
        ]
        if len(candidates) == 1:
            return candidates[0], False
        if len(candidates) > 1:
            return None, True
        return None, False
    if assignee:
        candidates = [item for item in tasks if not item.cancelled and item.assignee == assignee]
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
        parts.append("对应事项或通知人不明确，无法自动匹配，请核对原通知")
    if task.conflict:
        parts.append("不同通知的截止时间冲突，未明确改期，请核对原消息")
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
        # 摘要和建议共用这段证据说明。聊天原文无法证明用户是否已确认。
        parts.append(f"{original}；{when}的通知改期至 {_fmt(task.due)}，请核对通知原文")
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


def _clauses(rows, hints):
    for ref, row in sorted(enumerate(rows, 1), key=lambda pair: _order_key(pair[1])):
        hint = hints.get(ref)
        body = row.get("body", "")
        parts = [p.strip() for p in re.split(r"[;；\n]", body) if p.strip()]
        # "旧安排作废；改到…" is a single amendment, even across lines.
        combine = any(notices.old_slot_only(p) for p in parts) and _RESCHEDULE_RE.search(body)
        if not combine and len(parts) > 1 and all(
            _ACTION_RE.search(p) or _RESCHEDULE_RE.search(p) or next(requests(p), None)
            for p in parts
        ):
            for part in parts:
                yield row, part, hint if hint and hint.action in part else None
        else:
            yield row, body.strip(), hint


def suggest(rows, *, hints=None, cancelled=None):
    """rows 是已经授权的 ChatMessage 列表，只返回建议，不写库。"""
    tasks = []
    by_key = {}
    senders = {}
    rows = list(rows)
    for row in rows:
        senders.setdefault(row.get("source_id"), set()).add(row.get("sender", ""))

    for row, body, hint in _clauses(rows, hints or {}):
        if not body or body.endswith(("？", "?")):
            continue

        if notices.availability_only(body):
            continue
        if re.search(r"(?:并未|没有|不会|不再|未|不|别|不要)取消", body) and not _RESCHEDULE_RE.search(body):
            continue
        sent = _parse_sent(row["sent_at"])
        assignee = _extract_assignee(body) or (hint.assignee if hint else "")
        if not assignee:
            assignee = notices.addressee(body, senders[row.get("source_id")])
        topic = _topic(body)
        change = _RESCHEDULE_RE.search(body)
        when, old_slot = notices.active_change(body, change)
        due, invalid = _extract_due(when, sent)
        channel = _CHANNEL_CHANGE.search(body)
        location = channel[1] if channel else _location(body) or (hint.location if hint else "")
        is_update = bool(change) and not (channel and due is None)
        if _DEFER_SUBMISSION.search(body) and (topic or assignee or tasks):
            is_update = True
        is_cancel = bool(_CANCEL_RE.search(body)) and not (is_update and old_slot)
        rule_action = _ACTION_RE.search(body)
        requested, blocked = _review_request(body)
        grounded = next(requests(body), None)
        if grounded and not (is_update or is_cancel):
            requested = grounded.title
            location = grounded.location or location
        elif not (is_update or is_cancel):
            if "签到" in body and not re.search(r"签到(?:表|二维码|链接|入口|记录)", body):
                venue = re.search(r"(?:到|在|前往)([\w·-]{2,30}?)(?:进行)?签到", body)
                if venue:
                    location = venue[1]
                requested = "到" + location + "签到" if location else "签到"
            elif not requested and not topic:
                requested = notices.event_title(body)
        if (blocked or (not grounded and blocked_request(body))) and not (is_update or is_cancel):
            continue
        if requested and not (is_update or is_cancel):
            # An instruction to check a report is distinct from submitting it.
            if not (grounded and requested.startswith("提交") and topic):
                topic = requested
        else:
            requested = ""
        action = bool(requested or rule_action or hint or is_update)
        if not action and not location and not is_cancel:
            continue
        is_note = bool(_NOTE_RE.search(body))
        msg_id = row["msg_id"]
        sender = row.get("sender", "")

        task, ambiguous = None, False
        if is_update or is_cancel or channel:
            task, ambiguous = notices.subject_match(tasks, body, assignee)
        if not task and not ambiguous and not topic:
            if is_cancel and not notices.generic_cancel(body) and not assignee:
                continue
            if is_update and notices.named_change(body, change):
                ambiguous = True
        if not task and not ambiguous:
            task, ambiguous = _find_task(tasks, by_key, assignee, topic)
        if task and task.cancelled:
            task = None
        if not topic and not (is_update or is_cancel or is_note or channel) and (
            hint or (action and not location)
        ):
            task, ambiguous = None, False
        follow_up = is_update or is_cancel or (location and not hint) or is_note
        if task is None and not ambiguous and not topic and not assignee and follow_up:
            active = [t for t in tasks if not t.cancelled]
            if len(active) == 1:
                task = active[0]
            else:
                matches = [item for item in active if item.sender == sender]
                if len(matches) == 1:
                    task = matches[0]
                elif tasks:
                    ambiguous = True

        # A different sender cannot silently change or cancel someone else's notice.
        if task and task.sender != sender and (is_update or is_cancel or channel):
            task, ambiguous = None, True

        if is_cancel:
            if task is not None:
                task.cancelled = True
                task.evidence_ids.append(msg_id)
            continue

        if channel and not is_update:
            if task is not None:
                task.location = location
                task.evidence_ids.append(msg_id)
            continue

        if is_note and not is_update and not location:
            if task is not None:
                task.evidence_ids.append(msg_id)
            continue

        has_task_intent = action and (
            bool(topic) or bool(assignee) or due is not None or invalid or "请" in body or hint
        )
        is_detail = not is_update and not has_task_intent and bool(location)
        if is_detail:
            target = task
            if target is None and tasks and not assignee and not topic:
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
            title = (topic or assignee or "事项") + ("改期" if is_update else "") + "（待核对）"
            task = _Task(title, assignee, topic, None, msg_id, sender)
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
                task.conflict = False
                # A free-text title can contain the obsolete date and venue.
                if due is not None and re.search(r"\d+[年月日号点时:]|今天|明天|后天|[周星期][一二三四五六日天]",task.title):
                    task.title = _title(body)
                    task.location = location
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
                if location and (channel or not task.location):
                    task.location = location
                task.is_update = True
                task.evidence_ids.append(msg_id)
            continue

        if task is None or task.cancelled:
            title = requested or (
                hint.action if hint and (not topic or not rule_action) else _title(body)
            )
            task = _Task(title, assignee, topic, due, msg_id, sender)
            task.invalid_time = invalid
            task.has_vague_time = due is None and bool(_VAGUE_RE.search(body))
            if location:
                task.location = location
            tasks.append(task)
            if topic:
                by_key[(assignee, topic)] = task
        else:
            if due is not None and task.due is not None and task.due != due:
                task.conflict = True
                task.due = None
            elif due is not None and not task.conflict:
                task.due = due
                task.update_sent = sent
                task.invalid_time = False
            if location and not task.location:
                task.location = location
            task.evidence_ids.append(msg_id)

    result = []
    for task in tasks:
        if task.cancelled:
            if cancelled is not None:
                cancelled.append(task.evidence_ids)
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
                "evidence_ids": list(dict.fromkeys(task.evidence_ids)),
            }
        )
    return result
