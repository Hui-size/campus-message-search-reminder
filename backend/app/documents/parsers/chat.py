"""本地联调格式。发送时间固定按上海时间（UTC+8）解释。"""

import re
from datetime import datetime, timedelta, timezone

from app.contracts import ContractError, ParsedMessage

SHANGHAI = timezone(timedelta(hours=8))
STAMP = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
# 日期形状只用于判断“这行是否试图写一条记录”；真正的格式校验仍用 STAMP。
DATE_SHAPE = (
    r"\d{4}(?:[-/]\d{1,2}[-/]\d{1,2}|"
    r"\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)"
)
DATE_AT_START = re.compile(rf"^(?P<date>{DATE_SHAPE})(?P<rest>.*)$")
# 日期后的“疑似时间字段”允许的字符。这里只判断记录意图，不判断时间是否
# 合法；0901、09.01、09、09:xx、9时30分等坏格式都交给后续 STAMP 校验报错。
_TIME_HINT_CHARS = frozenset("0123456789:：.．时点分秒hHxX")
EXPLICIT_TIME_PLACEHOLDERS = {
    "未知",
    "未知时间",
    "时间未知",
    "无效时间",
    "时间无效",
    "--",
    "—",
    "-",
    "n/a",
    "null",
    "none",
}


def _looks_like_time_field(value: str) -> bool:
    """判断日期后的片段是否像时间栏，而不要求时间本身合法。

    紧凑数字（0901）、点号、冒号、中文时分、``h/H`` 和 ``x/X`` 占位都按时间
    意图处理；只要它由时间相关字符组成，并含数字或冒号，就交给字段校验。
    含普通文字的片段（如“提交材料”“之前完成”）不会命中。
    """

    compact = "".join(value.split())
    if re.match(r"^[0-9]{1,2}[:：]", compact):
        return True
    if not compact or not all(char in _TIME_HINT_CHARS for char in compact):
        return False
    return any(char.isdigit() for char in compact) or ":" in compact or "：" in compact


def _looks_like_record_start(line: str) -> bool:
    """判断一行是否明显在写一条新记录，而不是多行续文。

    - 日期后跟疑似时间字段时，只要出现竖线就按记录校验；时间是否合法由
      ``STAMP`` 决定，因此缺冒号、点号分隔、非法时分等坏格式都会报告准确
      行号，而不是被并入上一条正文；
    - 仅有日期时要求至少两个竖线，以识别缺时分的记录；
    - 日期后跟自然语言（如“2026-12-28 提交材料”）仍视为续文。
    """

    candidate = line.lstrip()
    if "|" not in candidate:
        return False
    stamp = candidate.split("|", 1)[0].strip()
    match = DATE_AT_START.fullmatch(stamp)
    if match is None:
        return False
    remainder = match.group("rest").strip()
    if remainder:
        return _looks_like_time_field(remainder)
    return candidate.count("|") >= 2


def _is_markdown_table_row(line: str) -> bool:
    """识别结构完整的 Markdown 表格行，保留为正文续文。"""

    candidate = line.strip()
    return (
        candidate.startswith("|")
        and candidate.endswith("|")
        and candidate.count("|") >= 2
    )


def _looks_like_untimed_record(line: str) -> bool:
    """识别时间栏缺失/无效占位但其余两栏像记录的行。

    完整 Markdown 表格行（首尾都有竖线）优先按表格续文保留；其余
    ``时间 | 发送人 | 正文`` 三栏形状中，空时间或明确占位符均视为缺时间。
    该判断与发送人是否已在批次中出现无关，避免新发送人的坏记录被吞并。
    """

    if _is_markdown_table_row(line):
        return False
    parts = line.strip().split("|", 2)
    if len(parts) != 3:
        return False
    stamp, sender, body = (part.strip() for part in parts)
    if not sender or not body:
        return False
    token = stamp.casefold()
    return not token or token in EXPLICIT_TIME_PLACEHOLDERS


def _untimed_error(line_no: int) -> ContractError:
    return ContractError(
        "VALIDATION_ERROR",
        f"第 {line_no} 行缺少发送时间，"
        "格式应为 YYYY-MM-DD HH:MM | 发送人 | 正文",
    )


def parse_chat(text: str) -> list[ParsedMessage]:
    rows = []
    for line_no, line in enumerate(text.splitlines(), 1):
        if line_no == 1:
            line = line.removeprefix("\ufeff")
        if not line.strip() and not rows:
            continue
        # 不以记录意图开头的行视为上一条消息的续行；保留原始空白和竖线。
        if rows and not _looks_like_record_start(line):
            if _looks_like_untimed_record(line):
                raise _untimed_error(line_no)
            rows[-1]["body"].append(line)
            continue
        if not rows and not _looks_like_record_start(line):
            raise _untimed_error(line_no)

        parts = line.split("|", 2)
        if len(parts) != 3:
            raise ContractError(
                "VALIDATION_ERROR", f"第 {line_no} 行应为 时间 | 发送人 | 正文"
            )
        stamp, sender, body = parts[0].strip(), parts[1].strip(), parts[2].strip()
        if not stamp or not sender or not body.strip():
            raise ContractError(
                "VALIDATION_ERROR", f"第 {line_no} 行时间、发送人或正文为空"
            )
        if len(sender) > 255:
            raise ContractError(
                "VALIDATION_ERROR", f"第 {line_no} 行发送人超过 255 字符"
            )
        if not STAMP.fullmatch(stamp):
            raise ContractError(
                "VALIDATION_ERROR",
                f"第 {line_no} 行时间格式应为 YYYY-MM-DD HH:MM",
            )
        try:
            sent = datetime.strptime(stamp, "%Y-%m-%d %H:%M").replace(
                tzinfo=SHANGHAI
            )
        except ValueError as exc:
            raise ContractError(
                "VALIDATION_ERROR", f"第 {line_no} 行日期或时间无效"
            ) from exc
        rows.append(
            {
                "seq": len(rows) + 1,
                "sent_at": sent,
                "sender": sender,
                "body": [body],
            }
        )
    if not rows:
        raise ContractError("EMPTY_FILE", "聊天记录为空")
    for row in rows:
        row["body"] = "\n".join(row["body"])
    return rows
