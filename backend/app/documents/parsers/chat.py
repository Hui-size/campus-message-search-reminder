"""本地联调格式。发送时间固定按上海时间（UTC+8）解释。"""

import re
from datetime import datetime, timedelta, timezone

from app.contracts import ContractError, ParsedMessage

SHANGHAI = timezone(timedelta(hours=8))
STAMP = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
STAMP_PREFIX = re.compile(r"^\d{4}[-/年]")


def parse_chat(text: str) -> list[ParsedMessage]:
    rows = []
    for line_no, line in enumerate(text.splitlines(), 1):
        if line_no == 1:
            line = line.removeprefix("\ufeff")
        if not line.strip() and not rows:
            continue
        # 不以日期开头的行视为上一条消息的续行；保留原始空白和竖线。
        if rows and not STAMP_PREFIX.match(line.lstrip()):
            rows[-1]["body"].append(line)
            continue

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
