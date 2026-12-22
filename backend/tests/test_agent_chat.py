from app.agent.suggestions import suggest


def row(seq, msg_id, sender, sent_at, body):
    return {
        "user_id": "u-demo",
        "kb_id": "kb-demo",
        "doc_id": "doc-demo",
        "source_id": "src-demo",
        "msg_id": msg_id,
        "seq": seq,
        "sender": sender,
        "sent_at": sent_at,
        "body": body,
    }


COURSE_GROUP_ROWS = [
    row(1, "msg-1", "张老师", "2026-12-21T10:00:00+08:00", "蓝组请在本周五 17:00 前提交项目报告。"),
    row(2, "msg-2", "林同学", "2026-12-21T10:02:00+08:00", "交到哪里？"),
    row(3, "msg-3", "张老师", "2026-12-21T10:03:00+08:00", "交到学习通，格式为 PDF。"),
    row(4, "msg-4", "张老师", "2026-12-22T09:00:00+08:00", "蓝组报告改到 12 月 28 日 18:00 截止，提交方式不变。"),
    row(5, "msg-5", "林同学", "2026-12-22T09:01:00+08:00", "收到，谢谢老师。"),
]


def test_course_group_reschedule():
    out = suggest(COURSE_GROUP_ROWS)
    assert len(out) == 1
    s = out[0]
    assert s["title"] == "提交项目报告"
    assert s["assignee"] == "蓝组"
    assert s["location"] == "学习通"
    assert s["due_at"] == "2026-12-28T18:00:00+08:00"
    assert s["remind_at"] is None
    assert s["needs_review"] is True
    assert s["evidence_ids"] == ["msg-1", "msg-3", "msg-4"]
    assert "12 月 25 日" in s["reason"]
    assert "12 月 28 日" in s["reason"]
    assert "核对" in s["reason"] or "确认" in s["reason"]