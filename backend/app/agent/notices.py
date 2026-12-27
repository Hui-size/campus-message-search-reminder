"""Identify the subject and active deadline of a follow-up notice."""
import re

# A deadline change can explicitly invalidate the previous slot in either order.
_OLD = re.compile(r"原来|原定|原先|原本|原时间|原计划|旧时间|之前的|此前的|原截止|旧截止|原安排")
_RELEASE = re.compile(r"取消|作废|失效|不用|无需|不必|不再|撤销|废止")
_STATUS = re.compile(r"(?:入口|通道|窗口|链接|系统|平台).{0,10}(?:开放|开启|开通|开了|关闭|通知|上线|恢复)")
_EVENT = re.compile(r"(?:参加|出席)([\w·-]{2,24}?)(?=[，。；！、,;!\s]|$)")
_VERB = re.compile(r"^(?:发送|上传|提交|归还|送达|带上|寄送|转交|打印|整理|核对|检查|归档|参加|出席|完成|汇总|报名)")
_GENERIC = re.compile(
    r"^(?:请注意|通知|大家|各位|现在|本次|这次|上述|以上|此前|这个|该|这项|原定|原来|原|的|"
    r"任务|事项|安排|活动|计划|时间|截止|日期|临时|全部|已|正式|先|暂时|"
    r"取消|作废|撤销|不用交|无需提交|不用提交|了|[，。！!、\s])+$"
)


def old_slot_only(text):
    return bool(_OLD.search(text) and _RELEASE.search(text))


def availability_only(body):
    """Remove status-only sentences for the intent check, not the evidence."""
    if not _STATUS.search(body):
        return False
    return not re.search(
        r"请|务必|记得|需要|必须|麻烦|截止|前交|前提交|前上传|前完成|改到|改为|取消|延期",
        body,
    )


def active_change(body, change):
    """Keep only the replacement time when a notice mentions two slots."""
    if not change:
        return body, False
    tail = body[change.end():]
    # The obsolete date can follow the new date even without punctuation.
    tail = _OLD.split(tail, maxsplit=1)[0]
    obsolete = old_slot_only(body) or bool(
        re.search(r"(?:取消|作废|撤销).{0,12}(?:时间|安排|场次)", body[:change.start()])
    )
    if re.search(r"(?:整个|本次|该项|最终|现已).{0,12}(?:取消|撤销)", body[change.end():]):
        obsolete = False
    return tail, obsolete


def event_title(body):
    match = _EVENT.search(body)
    if match and not match[1].startswith(("了", "过", "的")):
        return "参加" + match[1]
    return ""


def subject_match(tasks, body, assignee):
    """Prefer a specific object over a related broad topic like '答辩'."""
    matches = []
    for task in tasks:
        if task.cancelled or (assignee and task.assignee and task.assignee != assignee):
            continue
        obj = _VERB.sub("", task.title, count=1)
        if len(obj) >= 2 and obj.casefold() in body.casefold():
            matches.append((len(obj), task))
    if not matches:
        return None, False
    longest = max(length for length, _ in matches)
    candidates = [task for length, task in matches if length == longest]
    return (candidates[0], False) if len(candidates) == 1 else (None, True)


def generic_cancel(body):
    return bool(_GENERIC.fullmatch(re.split(r"[，,。；;]", body)[0].strip()))


def named_change(body, change):
    """An unmatched named event must not move the only unrelated task."""
    if not change:
        return False
    prefix = re.split(r"[，,。；;]", body[:change.start()])[-1].strip()
    return bool(re.search(r"(?:赛|典礼|活动|合影|会|培训|讲座|排练|演出|聚餐|面试|课程|考试|清单|表格|照片|视频|材料|文件|作业|PPT)(?:的)?(?:截止)?(?:时间)?$", prefix, re.I))


_ADDRESSEE = re.compile(
    r"(?:^|[。！,，\n])(?:请|麻烦)@?([\w·-]{2,20}?)(?=在|于|务必|负责|把|将)"
    r"|^@?([\w·-]{2,20})[，,]\s*(?=请|麻烦)"
)


def addressee(body, senders):
    """Only recover an explicitly addressed name seen in this conversation."""
    match = _ADDRESSEE.search(body)
    if not match:
        return ""
    name = match[1] or match[2]
    return name if name in senders else ""
