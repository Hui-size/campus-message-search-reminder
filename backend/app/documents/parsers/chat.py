"""本地联调格式。发送时间固定按上海时间（UTC+8）解释。"""

import re
from datetime import datetime, timedelta, timezone

from app.contracts import ContractError, ParsedMessage

SHANGHAI = timezone(timedelta(hours=8))
STAMP = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
# 日期形状的“记录开头”只用于区分坏记录和普通续文；真正的格式校验仍用 STAMP。
# 时间栏只允许日期/时间字符，避免把“2026-12-28 提交材料 | 负责人 | 备注”这类
# 自然续文误判成新记录。
RECORD_STAMP = re.compile(
    r"^\d{4}(?:[-/]\d{1,2}[-/]\d{1,2}|\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)"
    r"[\d\s:.-]*$"
)
EXPLICIT_TIME_PLACEHOLDERS = {
    "未知",
    "未知时间",
    "时间未知",
    "--",
    "—",
    "-",
    "n/a",
    "null",
    "none",
}


def _looks_like_record_start(line: str) -> bool:
    """判断一行是否明显是在写一条新记录，而不是多行续文。

    仅以年份开头的普通句子（如“2026年12月28日前提交”）没有竖线，仍应作为
    续文保留；只有日期形状且至少出现两个竖线时才按记录行校验，避免把自然
    续文误报成缺时间。
    """

    candidate = line.lstrip()
    if candidate.count("|") < 2:
        return False
    stamp = candidate.split("|", 1)[0].strip()
    return bool(RECORD_STAMP.match(stamp))


def _looks_like_untimed_record(line: str, senders: set[str]) -> bool:
    """识别“时间、发送人、正文三栏齐全但时间缺失”的明显记录行。

    - 明确写着“未知/时间未知/--/N/A”等占位符的三栏行，直接视为缺时间；
    - 时间栏为空的三栏行只有在发送人已经出现过时才视为缺时间，避免把
      ``| 项目 | 说明 |`` 这类 Markdown 表格续文误报成坏记录。
    """

    parts = line.strip().split("|", 2)
    if len(parts) != 3:
        return False
    stamp, sender, body = (part.strip() for part in parts)
    if not sender or not body:
        return False
    token = stamp.casefold()
    if token in EXPLICIT_TIME_PLACEHOLDERS:
        return True
    return not token and sender in senders


def _untimed_error(line_no: int) -> ContractError:
    return ContractError(
        "VALIDATION_ERROR",
        f"第 {line_no} 行缺少发送时间，"
        "格式应为 YYYY-MM-DD HH:MM | 发送人 | 正文",
    )


def parse_chat(text: str) -> list[ParsedMessage]:
    rows = []
    senders: set[str] = set()
    for line_no, line in enumerate(text.splitlines(), 1):
        if line_no == 1:
            line = line.removeprefix("\ufeff")
        if not line.strip() and not rows:
            continue
        # 不以日期开头的行视为上一条消息的续行；保留原始空白和竖线。
        if rows and not _looks_like_record_start(line):
            if _looks_like_untimed_record(line, senders):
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
        senders.add(sender)
    if not rows:
        raise ContractError("EMPTY_FILE", "聊天记录为空")
    for row in rows:
        row["body"] = "\n".join(row["body"])
    return rows
