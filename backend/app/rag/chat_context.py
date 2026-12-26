"""Resolve conversational wording only inside the selected chat(s)."""

import re
from datetime import datetime, timedelta

from app.core.timefmt import BEIJING, parse_time

from .chat_dates import normalize, number

# Related expressions for retrieval, never for literal counts or source text.
FAMILIES = tuple(
    tuple(s.split())
    for s in (
        "外拍 采风 户外摄影 外景拍摄",
        "团建 团队建设 团队活动",
        "例会 周会 周例会",
        "碰头会 碰头会议 碰头沟通",
        "上线 发布上线 投产 部署上线",
        "回滚 回退 版本回退",
        "故障 宕机 服务中断 异常停机",
        "复盘 事后总结 回顾分析",
        "报销 费用报销 报账 报帐",
        "缴费 交费 缴款",
        "聚餐 聚会吃饭 聚个餐 聚一下餐 家宴",
        "接送 接孩子 接娃 接小孩",
        "体检 健康检查 身体检查",
        "快递 包裹 快件",
        "取件 取货 自提 领取包裹",
        "停水 暂停供水 停止供水",
        "停电 断电 暂停供电",
        "维修 检修 修理",
        "志愿服务 义工活动 志愿者活动",
        "培训 培训课 培训班",
        "考试 测验 考核",
        "开学 返校 报到",
        "答辩 毕业答辩",
        "报名 报名登记 报名参加",
        "排班 值班安排 轮班",
        "截止时间 截止日期 最晚时间 最迟时间 死线",
    )
)

VOCABULARY = frozenset(k for group in FAMILIES for k in group)


def related(text):
    return tuple(
        dict.fromkeys(
            word
            for group in FAMILIES
            if any(k in text for k in group)
            for word in group
            if word not in text
        )
    )


def search_query(text):
    if re.search(r'[“「『"]|包含|字样|原话|原文', text):
        return text
    return " ".join([text, *related(text)[:8]])


def resolve_names(text, names):
    if not names:
        return text
    options = {}
    for name in names:
        if not name:
            continue
        variants = set()
        base = re.split(r"[-_（(【/·\s]", name)[0]
        variants.update(
            re.findall(r"[（(【]([a-zA-Z\u4e00-\u9fff]{2,12})[）)】]", name)
        )
        if len(base) >= 2 and base != name:
            variants.add(base)
        if re.fullmatch(r"[\u4e00-\u9fff]{2,3}", base) and not re.search(
            r"老师|同学|经理|师傅|小组|通知|助手|管理员", base
        ):
            variants.update(prefix + base[0] for prefix in ("小", "老", "阿"))
            variants.update(
                base[0] + role
                for role in ("同学", "老师", "经理", "总", "师傅", "哥", "姐")
            )
        if re.fullmatch(r"[\u4e00-\u9fff](老师|同学|经理|师傅|组长|助教)", base):
            variants.update(prefix + base[0] for prefix in ("小", "老", "阿"))
        if base.isascii() and len(base) >= 2:
            variants.add(base.casefold())
        for v in variants:
            if (
                v in text.casefold()
                and v not in names
                and v
                not in {
                    "小学",
                    "小区",
                    "小组",
                    "小时",
                    "老师",
                    "老板",
                    "老人",
                    "大家",
                    "老家",
                }
            ):
                options.setdefault(v, set()).add(name)
    if not options:
        return text
    # Never rewrite an exact roster name or a quoted literal.
    protected = sorted((s for s in names if s and s in text), key=len, reverse=True)
    choices = sorted(
        (v for v in options if v in text.casefold()), key=len, reverse=True
    )
    if not choices:
        return text
    pattern = r'[“「『"][^”」』"]*[”」』"]|' + "|".join(
        map(re.escape, protected + choices)
    )

    def replace(m):
        v = m[0]
        if v in names or v.casefold() not in options:
            return v
        if v.isascii() and (
            re.search(r"[a-zA-Z]", text[m.end() : m.end() + 1])
            or re.search(r"[a-zA-Z]$", text[: m.start()])
        ):
            return v
        if v.startswith(("小", "老", "阿")) and re.match(
            r"组|区|板|师|家|时|月|年|周[一二三四五六日]", text[m.end() :]
        ):
            return v
        candidates = options[v.casefold()]
        if len(candidates) != 1:
            raise ValueError(f"“{v}”可能指多位发送人，请写明完整群昵称。")
        return next(iter(candidates))

    return re.sub(pattern, replace, text, flags=re.IGNORECASE)


EVENT = re.compile(
    r"(?:(\d{4})年)?([\u4e00-\u9fa5A-Za-z0-9]{2,16}?)(当天|那天|的时候|前几天|后几天|[前后][一二两三四五六七八九十\d]{1,2}天)"
)
DATE = re.compile(r"(?:(\d{4})[年./-])?(\d{1,2})[月./-](\d{1,2})(?:[日号]|(?!\d))")


def event_period(text, rows):
    """Use a unique explicit event date. Never use the announcement's send time."""
    text = normalize(text)
    m = EVENT.search(text)
    if (
        not m
        or re.search(r"\d月|\d日|\d号", m[2])
        or re.search(r'[“「『"]|包含|字样', text)
    ):
        return text, ""
    event = re.sub(
        r"^(?:请问|请|帮我|我想知道|麻烦|统计|查一下|总结|整理|看看|在|关于|那次|这次|的)+",
        "",
        m[2],
    )
    if len(event) < 2 or re.search(
        "最近|过去|星期|上周|本周|今天|昨天|今年|去年|上个?月|这个?月", event
    ):
        return text, ""
    dates = set()
    invalidated = False
    for row in rows:
        for clause in re.split(r"[。！；\n]", row["body"]):
            if event not in clause or re.search(r"[?？]|吗$", clause):
                continue
            if re.search("取消|待定|暂缓|另行通知", clause):
                invalidated = True
                continue
            if re.search("可能|暂定|预计|建议", clause):
                continue
            for hit in DATE.finditer(clause):
                year = int(
                    hit[1] or parse_time(row["sent_at"]).astimezone(BEIJING).year
                )
                if not hit[1]:
                    prefix = clause[: hit.start()]
                    if prefix.endswith("明年"):
                        year += 1
                    elif prefix.endswith("去年"):
                        year -= 1
                if m[1] and year != int(m[1]):
                    continue
                try:
                    dates.add(datetime(year, int(hit[2]), int(hit[3]), tzinfo=BEIJING))
                except ValueError:
                    continue
    if invalidated or len(dates) != 1:
        raise ValueError(f"无法唯一确定“{event}”的日期，请补充具体年月日。")
    a = b = dates.pop()
    when = m[3]
    if when[0] in "前后":
        n = 3 if "几" in when else number(when[1:-1])
        if not 1 <= n <= 99:
            raise ValueError("请提供 1 至 99 天的范围。")
        if when.startswith("前"):
            a, b = a - timedelta(days=n), b - timedelta(days=1)
        else:
            a, b = a + timedelta(days=1), b + timedelta(days=n)
    label = a.strftime("%Y年%m月%d日")
    if b != a:
        label += "至" + b.strftime("%Y年%m月%d日")
    rewritten = text[: m.start()] + label + text[m.end() :]
    return rewritten, f"按“{event}{when}”对应的 {label} 筛选发送时间。"


FOLLOW_EVENT = re.compile(
    r"^(?:(?:那|这个|那个|上次(?:说的|提到的)?|之前(?:说的|提到的)?|刚才(?:说的|提到的)?)*(?:活动|事情|事项|安排|项目|会议|这事|它)?(?:后来|最后|最终|现在|改到|改成|定在|还办|取消了|在哪|几点|地点呢|时间呢|结果呢|进展呢))"
)


def follow_topic(question, recent):
    if not FOLLOW_EVENT.match(question):
        return question
    for item in reversed(recent[-6:]):
        if item["role"] != "user":
            continue
        prior = normalize(item["content"])
        if FOLLOW_EVENT.match(prior):
            continue
        subject = re.sub(
            r"^(?:请问|帮我|查一下|我想知道|关于|有关|看看|找出)+", "", prior
        )
        subject = re.split(
            r"几点|何时|什么时候|怎么|在哪|哪里|什么|安排|的消息|的时间|的地点|后来|最后|最终|定在|哪天|有没有|进展|情况",
            subject,
        )[0].rstrip("的是")
        if 2 <= len(subject) <= 36 and not re.search(
            r"谁|几条|多少|发言|说了|群聊|统计", subject
        ):
            return subject + " " + question
        break
    return question


def latest_change(rows, key="body"):
    if len({r["source_id"] for r in rows}) != 1:
        return None
    for row in reversed(rows):
        body = row[key]
        if re.search(
            r"改[到为成至用]|推迟|延至|提前到|更正为|调整[为至]|取消|最终(?:在|定|确认|确定|安排)|再确认一次",
            body,
        ):
            if re.search(r"[?？]|吗|是否|可能|拟改|打算|建议|要不要|未确定|暂定", body):
                return None
            return row
    return None
