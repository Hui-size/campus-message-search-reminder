"""Ground short verb-object titles in a single Chinese request clause."""
from dataclasses import dataclass
import re

# Directional complements belong to the verb, not to the object or destination.
_FORMS = {
    "归还": ("归还", "还给", "还到", "还至", "交还", "返还", "还回"),
    "发送": ("发送给", "发送到", "发送至", "发送", "发给", "发到", "发至"),
    "上传": ("上传到", "上传至", "上传", "传到", "传至"),
    "提交": ("提交到", "提交至", "提交给", "提交", "上交", "交给", "交到", "交至"),
    "送达": ("送到", "送至", "送给"),
    "带上": ("带到", "带去", "带来", "带上"),
    "寄送": ("寄到", "寄给", "寄至"),
    "转交": ("转交给", "转交"),
    "打印": ("打印",),
    "整理": ("整理",),
    "核对": ("核对",),
    "检查": ("检查",),
    "归档": ("归档",),
}
_VERBS = {form: verb for verb, forms in _FORMS.items() for form in forms}
_PATTERN = re.compile(
    r"(?:把|将(?!于|在|会|要|来|由))\s*(?P<object>[^，,。；;！？?!\n]{1,32}?)\s*"
    r"(?P<verb>" + "|".join(sorted(_VERBS, key=len, reverse=True)) + r")"
)
_DIRECT = re.compile(
    r"(?P<verb>归还|交还|返还|还(?=书|图书|教材))"
    r"(?P<object>[\w《》·-]{1,24})$"
)
_COUNT = re.compile(r"^(?:[这那][一二两三四五六七八九十几\d]*|[一二两三四五六七八九十几\d]+)[本份张套台件册个](?=.)")
_REQUEST = re.compile(r"请|麻烦|务必|记得|别忘了|需要|必须|负责|前$|之前$")
_BLOCK = re.compile(r"我(?:们)?(?:将|打算|计划|准备|会)|已经|已将|已把|已归还|已返还|已交还|不用|无需|无须|不必|不再|不要|不需要|禁止|请勿|别(?!忘了)|是否|有没有|取消|了吗|[?？]")


@dataclass(frozen=True)
class Request:
    title: str
    location: str
    forms: frozenset[str]


def _match(clause):
    return _PATTERN.search(clause) or _DIRECT.search(clause)


def blocked_request(body):
    """Do not let a literal model quote turn a refusal or receipt into a request."""
    return any(
        _match(part) and (
            _BLOCK.search(part) or part.strip().endswith(("了", "吗", "呢"))
        )
        for part in re.split(r"[，,。；;！!\n]", body)
    )


def requests(body):
    """Yield only explicit requests. Never combine words from different clauses."""
    for clause in re.split(r"[，,。；;！!\n]", body):
        clause = clause.strip()
        match = _match(clause)
        if not match or _BLOCK.search(clause):
            continue
        before = clause[:match.start()].strip()
        if (before and not _REQUEST.search(before)
                and not re.search(r"(?:今天|明天|后天|周[一二三四五六日]|点|[：:]\d\d)$", before)):
            continue
        obj = match["object"].strip()
        rest = clause[match.end():].strip()
        if not obj or re.search(r"已经|不要|不用|无需|不必|已$|没$|别$|不$|请勿", obj):
            continue
        if rest.startswith(("了", "过了", "好了", "完了", "完毕", "完成")) or rest.endswith(("了", "吗", "呢")):
            continue
        form = match["verb"]
        verb = "归还" if form == "还" else _VERBS[form]
        if match.re is _DIRECT and obj.endswith(("了", "吗", "呢", "过", "成功", "完毕", "完成")):
            continue
        short = _COUNT.sub("", obj)
        objects = {obj, short}
        if short in {"书", "图书", "书籍"}:
            objects.update(("书", "图书", "书籍"))
            short = "图书"
        verbs = {verb, *_FORMS[verb]}
        if verb == "归还":
            verbs.add("还")
        if verb == "发送":
            verbs.add("发")
        if verb == "上传":
            verbs.add("传")
        if verb == "提交":
            verbs.add("交")
        target = ""
        if form.endswith(("到", "至", "去")) and re.fullmatch(r"[\w·-]{1,32}", rest):
            target = rest
        # A short model label may omit a modifier; retain the full source object.
        head = short.rsplit("的", 1)[-1]
        if 2 <= len(head) <= 16:
            objects.add(head)
        yield Request(verb + short, target, frozenset(v + o for v in verbs for o in objects))
