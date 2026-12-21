"""本地联调格式。发送时间固定按上海时间（UTC+8）解释。"""

import re
from datetime import datetime, timedelta, timezone

from app.contracts import ContractError, ParsedMessage

SHANGHAI = timezone(timedelta(hours=8))
STAMP = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")


def parse_chat(text: str) -> list[ParsedMessage]:
    rows = []
    for line_no, line in enumerate(text.splitlines(), 1):
        if not line.strip() and not rows:
            continue
        parts = [s.strip() for s in line.split("|", 2)]
        if not re.match(r"^\d{4}[-/年]", line.lstrip()) and rows:
            rows[-1]["body"].append(line)
            continue
        if (
            len(parts) != 3
            or len(parts[1]) > 255
            or not all(parts)
            or not STAMP.fullmatch(parts[0])
        ):
            raise ContractError(
                "VALIDATION_ERROR", f"第 {line_no} 行应为 时间 | 发送人 | 正文"
            )
        try:
            sent = datetime.strptime(parts[0], "%Y-%m-%d %H:%M").replace(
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
                "sender": parts[1],
                "body": [parts[2]],
            }
        )
    if not rows:
        raise ContractError("EMPTY_FILE", "聊天记录为空")
    for row in rows:
        row["body"] = "\n".join(row["body"])
    return rows
