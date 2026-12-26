"""Calendar expressions in chat questions. All windows are half-open Beijing time."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.core.timefmt import BEIJING

DAY = timedelta(days=1)
NUM = "零一二三四五六七八九"
POINT = re.compile(
    r"(?:(?P<year>[12]\d{3}年|前年|去年|今年|明年)"
    r"(?P<section>上半年|下半年|第?[一二三四1-4]季度)?"
    r"|(?=\d{1,2}月))"
    r"(?:(?P<month>\d{1,2})月(?:(?P<day>\d{1,2})[日号])?)?"
)
RELATIVE = re.compile(
    r"前天|昨天|昨日|今天|今日|明天|(?:上|本|这)(?:周|星期|礼拜)[一二三四五六日天]?"
    r"|(?:上|本|这)个?月|(?:最近|过去|近)(?:的)?(\d{1,4})天"
)
DEADLINE = re.compile(
    r"^(?:之前|前|当天)?(?:要|需要|必须|得)?(?:截止|到期|交什么|提交|要交|交的|开会|考试|答辩)"
)
RANGE = r"(?:到|至|~|～|—|–|-)"


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime
    label: str


def normalize(text):
    text = unicodedata.normalize("NFKC", text)
    # Keep day and hour separate before removing whitespace from ISO dates.
    text = re.sub(
        r"(?<!\d)([12]\d{3})[-/.](\d{1,2})[-/.](\d{1,2})(?:\s+|T)(?=\d{1,2}[:点时])",
        r"\1年\2月\3日",
        text,
    )
    text = re.sub(r"\s+", "", text).strip("。!?？！")
    text = re.sub(
        r"[二一][零〇一二三四五六七八九]{3}(?=年)",
        lambda m: "".join(str(NUM.index(c)) for c in m[0].replace("〇", "零")),
        text,
    )
    text = re.sub(
        r"(?<!\d)([12]\d{3})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)", r"\1年\2月\3日", text
    )
    text = re.sub(r"(?<!\d)([12]\d{3})[-/.](\d{1,2})(?!\d|月|年)", r"\1年\2月", text)
    text = re.sub(r"(?<!\d)([12]\d{3})(?=(?:到|至|[-~])?[12]\d{3}年)", r"\1年", text)
    text = re.sub(
        r"(?<!\d)([12]\d{3})(?:至|到|[-~])([12]\d{3})(?!\d|年)", r"\1年至\2年", text
    )
    text = re.sub(
        r"(?<!\d)((?:19|20)\d{2})(?=的?(?:聊天记录|信息|消息|谁|发言|有多少)|$)",
        r"\1年",
        text,
    )
    return re.sub(r"(?<=年)(\d{1,2})月(\d{1,2})(?!\d|日|号|点|时)", r"\1月\2日", text)


def number(value):
    if value.isdecimal():
        return int(value)
    if value == "两":
        return 2
    if "十" in value:
        left, right = value.split("十", 1)
        return 10 * (NUM.index(left) if left else 1) + (
            NUM.index(right) if right else 0
        )
    return NUM.index(value)


def next_month(start, count=1):
    year, month = divmod(start.month - 1 + count, 12)
    return start.replace(year=start.year + year, month=month + 1, day=1)


def calendar_point(match, year):
    token, section, month, day = match.group("year", "section", "month", "day")
    if token:
        year = (
            int(token[:-1])
            if token[0].isdigit()
            else year + {"前年": -2, "去年": -1, "今年": 0, "明年": 1}[token]
        )
    if section and month:
        raise ValueError
    start = datetime(year, int(month or 1), int(day or 1), tzinfo=BEIJING)
    if section:
        size = 6 if "半年" in section else 3
        index = int(section == "下半年") if size == 6 else number(section[-3]) - 1
        start = next_month(start, index * size)
        return start, next_month(start, size)
    return start, start + DAY if day else next_month(start, 1 if month else 12)


def relative_point(match, today):
    token = match[0]
    if match[1]:
        days = int(match[1])
        if not days:
            raise ValueError
        return today - (days - 1) * DAY, today + DAY
    if token.endswith("月"):
        start = next_month(today, -1 if token.startswith("上") else 0)
        return start, next_month(start)
    if re.search("周|星期|礼拜", token):
        start = today - DAY * (today.weekday() + (7 if token.startswith("上") else 0))
        if token[-1] in "一二三四五六日天":
            start += DAY * "一二三四五六日".index(token[-1].replace("天", "日"))
            return start, start + DAY
        return start, start + 7 * DAY
    start = (
        today
        + DAY
        * {"前天": -2, "昨天": -1, "昨日": -1, "今天": 0, "今日": 0, "明天": 1}[token]
    )
    return start, start + DAY


CLOCK = re.compile(
    r"(凌晨|早上|上午|中午|下午|傍晚|晚上)?(\d{1,2})(?::(\d{1,2})|[点时](半|一刻|三刻|\d{1,2}分?)?)"
)


def clock_offset(match, period=None):
    period = match[1] or period
    hour = int(match[2])
    token = (match[3] or match[4] or "0").rstrip("分")
    minute = {"半": 30, "一刻": 15, "三刻": 45}.get(token)
    if minute is None:
        minute = int(token)
    if (
        period in ("下午", "傍晚", "晚上")
        and hour < 12
        or period == "中午"
        and hour < 6
    ):
        hour += 12
    if period in ("凌晨", "上午") and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        raise ValueError("时间无效，请核对小时和分钟。")
    return timedelta(hours=hour, minutes=minute)


def clock_range(tail, day):
    """Explicit clocks on one day. Include the specified end minute in ranges."""
    first = CLOCK.match(tail)
    if not first:
        for period, (a, b) in {
            "凌晨": (0, 6),
            "早上": (6, 12),
            "上午": (6, 12),
            "中午": (11, 14),
            "下午": (12, 18),
            "晚上": (18, 24),
        }.items():
            if tail.startswith(period):
                return day + timedelta(hours=a), day + timedelta(hours=b), len(period)
        return None
    a = day + clock_offset(first)
    end = first.end()
    sep = re.match(RANGE, tail[end:])
    if sep:
        last = CLOCK.match(tail, end + sep.end())
        if not last:
            raise ValueError("请补全结束时间。")
        b = day + clock_offset(last, first[1])
        if b < a:
            raise ValueError("结束时间早于开始时间，请核对时间范围。")
        return a, b + timedelta(minutes=1), last.end()
    side = re.match("以前|之前|以后|之后|前|后|以来|起", tail[end:])
    if side:
        end += side.end()
        if "前" in side[0]:
            return day, a, end
        return (
            a + (timedelta(seconds=1) if "后" in side[0] else timedelta()),
            day + DAY,
            end,
        )
    unit = timedelta(minutes=1) if first[3] or first[4] else timedelta(hours=1)
    return a, a + unit, end


def extract_window(text, now, previous=None, *, sent_time=False):
    """Return residual text and a window. Avoid turning a due date into a send date."""
    today = now.astimezone(BEIJING).replace(hour=0, minute=0, second=0, microsecond=0)
    text = re.sub(r"(?<=[点时])零(?=[一二三四五六七八九]分)", "", text)
    text = re.sub(
        r"([一二两三四五六七八九]?十[一二三四五六七八九]?|[一二两三四五六七八九])(?=月|日|号|天|条|点|时|分)",
        lambda m: str(number(m[0])),
        text,
    )
    points = sorted(
        [*POINT.finditer(text), *RELATIVE.finditer(text)], key=lambda m: m.start()
    )
    if not points:
        if previous and previous.end - previous.start == DAY:
            match = re.match(
                r"(?:那|换成|改成)?(?=(?:上午|早上|中午|下午|晚上|凌晨)?\d{1,2}[:点时])",
                text,
            )
            if match:
                time = clock_range(text[match.end() :], previous.start)
                if time:
                    a, b, offset = time
                    end = match.end() + offset
                    return text[end:], Window(
                        a,
                        b,
                        previous.start.strftime("%Y年%m月%d日")
                        + text[match.end() : end],
                    )
        return text, None
    first = points[0]
    pos, end = first.span()
    base = previous.start.year if previous else today.year

    def parse(m, year):
        return calendar_point(m, year) if m.re == POINT else relative_point(m, today)

    if len(points) > 1 and (
        len(points) != 2 or not re.fullmatch(RANGE, text[end : points[1].start()])
    ):
        raise ValueError(
            "请明确要查的时间段，例如“2017年3月至5月”，或分别询问两个时段。"
        )
    try:
        start, stop = parse(first, base)
        if len(points) > 1:
            last = points[1]
            _, stop = parse(last, start.year)
            end = last.end()
        elif first.re == POINT and first["day"]:
            short = re.match(RANGE + r"(\d{1,2})[日号]", text[end:])
            if short:
                stop = start.replace(day=int(short[1])) + DAY
                end += short.end()
    except (ValueError, OverflowError):
        raise ValueError("日期无效，请检查年月日。") from None
    if start >= stop:
        raise ValueError("结束日期早于开始日期，请核对时间范围。")
    if not sent_time and (
        DEADLINE.match(text[end:])
        or re.search(r"截止(?:到|日期是|时间为)?$|改到$|延期至$", text[:pos])
    ):
        return text, None
    clock = clock_range(text[end:], start) if stop - start == DAY else None
    if clock:
        start, stop, offset = clock
        end += offset
        if not sent_time and DEADLINE.match(text[end:]):
            return text, None
        if start >= stop:
            raise ValueError("请核对时间范围。")
    ongoing = re.match(r"至今|到现在|以来", text[end:])
    if ongoing:
        stop = today + DAY
        end += len(ongoing[0])
        if stop <= start:
            raise ValueError("起始日期晚于今天，请核对时间范围。")
    boundary = re.match(r"以前|之前|之后|以后", text[end:])
    if boundary:
        if boundary[0] in ("之前", "以前"):
            start, stop = today.replace(year=1000, month=1, day=1), start
        else:
            start, stop = stop, today.replace(year=9999, month=1, day=1)
        end += len(boundary[0])
    rest = text[:pos].removesuffix("在").removesuffix("从") + text[end:].lstrip(
        "，,的里"
    )
    label = text[pos:end]
    if not boundary and first.re == POINT and not first["year"]:
        label = str(start.year) + "年" + label
    return rest, Window(start, stop, label)
