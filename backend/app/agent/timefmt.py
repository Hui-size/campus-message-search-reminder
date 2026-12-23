"""统一把时间转换为 Asia/Shanghai 后用于展示。"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    BEIJING = ZoneInfo("Asia/Shanghai")
except ZoneInfoNotFoundError:
    # Windows 未安装 tzdata 时仍保持北京时间；上海没有夏令时。
    BEIJING = timezone(timedelta(hours=8), "Asia/Shanghai")


def parse_time(value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(BEIJING)


def format_beijing(value):
    moment = parse_time(value)
    if moment is None:
        return ""
    return moment.strftime("%Y-%m-%d %H:%M")
