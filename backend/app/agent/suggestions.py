"""联调占位规则，只摘录原文，不推测日期或写入待办。"""

import re


def suggest(rows):
    actions = [
        r
        for r in rows
        if re.search("提交|截止|上交|报名|开会|参加|缴费|改到|延期", r["body"])
    ]
    if not actions:
        return []
    return [
        {
            "title": actions[-1]["body"][:120],
            "assignee": "",
            "location": "",
            "due_at": None,
            "remind_at": None,
            "needs_review": True,
            "reason": "规则摘录，请核对是否改期、取消或涉及多项任务，并填写时间。",
            "evidence_ids": [r["msg_id"] for r in rows],
        }
    ]
