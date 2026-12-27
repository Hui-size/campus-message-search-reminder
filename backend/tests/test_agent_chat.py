import pytest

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


def test_next_week_friday_is_not_this_week():
    rows = [
        row(
            1,
            "msg-1",
            "张老师",
            "2026-12-21T10:00:00+08:00",
            "蓝组请在下周五 17:00 前提交项目报告。",
        )
    ]
    out = suggest(rows)
    assert out[0]["due_at"] == "2027-01-01T17:00:00+08:00"


@pytest.mark.parametrize(
    "body",
    [
        "蓝组请在 2 月 30 日 18:00 前提交项目报告。",
        "蓝组请在 12 月 28 日 25:00 前提交项目报告。",
        "蓝组请在 25:00 前提交项目报告。",
    ],
)
def test_invalid_dates_and_times_are_left_empty(body):
    rows = [
        row(
            1,
            "msg-1",
            "张老师",
            "2026-12-21T10:00:00+08:00",
            body,
        )
    ]
    out = suggest(rows)
    assert len(out) == 1
    assert out[0]["due_at"] is None
    assert out[0]["needs_review"] is True
    assert "核对" in out[0]["reason"]


def test_project_and_experiment_reports_are_separate():
    rows = [
        row(
            1,
            "msg-1",
            "张老师",
            "2026-12-21T10:00:00+08:00",
            "蓝组请在 12 月 25 日 17:00 前提交项目报告。",
        ),
        row(
            2,
            "msg-2",
            "张老师",
            "2026-12-21T10:01:00+08:00",
            "蓝组请在 12 月 26 日 12:00 前提交实验报告。",
        ),
    ]
    out = suggest(rows)
    by_title = {item["title"]: item for item in out}
    assert set(by_title) == {"提交项目报告", "提交实验报告"}
    assert by_title["提交项目报告"]["evidence_ids"] == ["msg-1"]
    assert by_title["提交实验报告"]["evidence_ids"] == ["msg-2"]


def test_vague_update_clears_old_deadline():
    rows = COURSE_GROUP_ROWS + [
        row(
            6,
            "msg-6",
            "张老师",
            "2026-12-23T10:00:00+08:00",
            "蓝组报告延期，时间待定，另行通知。",
        )
    ]
    out = suggest(rows)
    assert len(out) == 1
    assert out[0]["due_at"] is None
    assert out[0]["needs_review"] is True
    assert "msg-6" in out[0]["evidence_ids"]
    assert "失效" in out[0]["reason"]


def test_multitask_channel_and_evidence_do_not_cross():
    rows = [
        row(
            1,
            "msg-1",
            "张老师",
            "2026-12-21T10:00:00+08:00",
            "蓝组请在 12 月 25 日 17:00 前提交项目报告。",
        ),
        row(
            2,
            "msg-2",
            "李老师",
            "2026-12-21T10:10:00+08:00",
            "红组请在 12 月 26 日 12:00 前报名答辩。",
        ),
        row(
            3,
            "msg-3",
            "张老师",
            "2026-12-21T10:20:00+08:00",
            "项目报告交到学习通。",
        ),
    ]
    out = {item["assignee"]: item for item in suggest(rows)}
    assert out["蓝组"]["location"] == "学习通"
    assert out["蓝组"]["evidence_ids"] == ["msg-1", "msg-3"]
    assert out["红组"]["location"] == ""
    assert out["红组"]["evidence_ids"] == ["msg-2"]


def test_location_follow_up_uses_sender_when_no_topic():
    rows = [
        row(
            1,
            "msg-1",
            "张老师",
            "2026-12-21T10:00:00+08:00",
            "蓝组请在 12 月 25 日 17:00 前提交项目报告。",
        ),
        row(
            2,
            "msg-2",
            "李老师",
            "2026-12-21T10:10:00+08:00",
            "红组请在 12 月 26 日 12:00 前报名答辩。",
        ),
        row(
            3,
            "msg-3",
            "张老师",
            "2026-12-21T10:20:00+08:00",
            "交到学习通。",
        ),
    ]
    out = {item["assignee"]: item for item in suggest(rows)}
    assert out["蓝组"]["location"] == "学习通"
    assert out["蓝组"]["evidence_ids"] == ["msg-1", "msg-3"]
    assert out["红组"]["evidence_ids"] == ["msg-2"]


def test_assignee_only_channel_notice_matches_that_task():
    rows = [
        row(
            1,
            "msg-1",
            "张老师",
            "2026-12-21T10:00:00+08:00",
            "蓝组请在 12 月 25 日 17:00 前提交项目报告。",
        ),
        row(
            2,
            "msg-2",
            "李老师",
            "2026-12-21T10:10:00+08:00",
            "红组请在 12 月 26 日 12:00 前报名答辩。",
        ),
        row(
            3,
            "msg-3",
            "张老师",
            "2026-12-21T10:20:00+08:00",
            "蓝组交到学习通。",
        ),
    ]
    out = {item["assignee"]: item for item in suggest(rows)}
    assert out["蓝组"]["location"] == "学习通"
    assert out["蓝组"]["evidence_ids"] == ["msg-1", "msg-3"]
    assert out["红组"]["evidence_ids"] == ["msg-2"]


def test_task_without_assignee_or_deadline_needs_review():
    rows = [
        row(
            1,
            "msg-1",
            "张老师",
            "2026-12-21T10:00:00+08:00",
            "请提交项目报告到学习通。",
        )
    ]
    out = suggest(rows)
    assert len(out) == 1
    assert out[0]["assignee"] == ""
    assert out[0]["location"] == "学习通"
    assert out[0]["due_at"] is None
    assert out[0]["needs_review"] is True
    assert out[0]["evidence_ids"] == ["msg-1"]


def test_ambiguous_time_is_left_empty():
    rows = [
        row(
            1,
            "msg-1",
            "张老师",
            "2026-12-22T09:00:00+08:00",
            "蓝组报告延期到下周再提交，具体时间待定。",
        )
    ]
    out = suggest(rows)
    assert len(out) == 1
    assert out[0]["due_at"] is None
    assert out[0]["needs_review"] is True
    assert "具体" in out[0]["reason"] or "待" in out[0]["reason"]


def test_chitchat_returns_empty():
    rows = [
        row(1, "msg-1", "小林", "2026-12-21T09:00:00+08:00", "早上好！"),
        row(2, "msg-2", "小许", "2026-12-21T09:01:00+08:00", "早，今天阳光真好。"),
    ]
    assert suggest(rows) == []


def test_two_tasks_have_independent_evidence():
    rows = [
        row(
            1,
            "msg-1",
            "张老师",
            "2026-12-21T10:00:00+08:00",
            "蓝组请在 12 月 25 日 17:00 前提交项目报告到学习通。",
        ),
        row(
            2,
            "msg-2",
            "李老师",
            "2026-12-21T10:10:00+08:00",
            "红组请在 12 月 26 日 12:00 前报名答辩。",
        ),
    ]
    out = {item["assignee"]: item for item in suggest(rows)}
    assert out["蓝组"]["evidence_ids"] == ["msg-1"]
    assert out["红组"]["evidence_ids"] == ["msg-2"]
    assert out["蓝组"]["location"] == "学习通"
    assert out["红组"]["location"] == ""


def test_repeated_reschedule_keeps_change_chain():
    rows = COURSE_GROUP_ROWS + [
        row(
            6,
            "msg-6",
            "张老师",
            "2026-12-23T10:00:00+08:00",
            "蓝组报告再次改至 12 月 29 日 16:00 截止。",
        )
    ]
    out = suggest(rows)
    assert len(out) == 1
    assert out[0]["due_at"] == "2026-12-29T16:00:00+08:00"
    assert out[0]["evidence_ids"] == ["msg-1", "msg-3", "msg-4", "msg-6"]


def test_vague_update_without_subject_uses_only_task():
    rows = COURSE_GROUP_ROWS + [
        row(
            6,
            "msg-6",
            "张老师",
            "2026-12-23T10:00:00+08:00",
            "延期，时间待定，另行通知。",
        )
    ]
    out = suggest(rows)
    assert len(out) == 1
    assert out[0]["due_at"] is None
    assert "msg-6" in out[0]["evidence_ids"]
    assert "失效" in out[0]["reason"]


def test_cross_batch_sorts_by_sent_at_before_seq():
    rows = [
        row(
            1,
            "msg-later",
            "张老师",
            "2026-12-22T09:00:00+08:00",
            "蓝组报告改到 12 月 28 日 18:00 截止。",
        ),
        row(
            1,
            "msg-earlier",
            "张老师",
            "2026-12-21T10:00:00+08:00",
            "蓝组请在本周五 17:00 前提交项目报告。",
        ),
    ]
    out = suggest(rows)
    assert len(out) == 1
    assert out[0]["due_at"] == "2026-12-28T18:00:00+08:00"
    assert out[0]["evidence_ids"] == ["msg-earlier", "msg-later"]


def test_duplicate_notifications_do_not_fake_another_reschedule():
    rows = [
        row(
            1,
            "msg-1",
            "张老师",
            "2026-12-21T10:00:00+08:00",
            "蓝组请在本周五 17:00 前提交项目报告。",
        ),
        row(
            2,
            "msg-2",
            "张老师",
            "2026-12-22T09:00:00+08:00",
            "蓝组报告改到 12 月 28 日 18:00 截止。",
        ),
        row(
            3,
            "msg-3",
            "张老师",
            "2026-12-22T09:01:00+08:00",
            "蓝组报告改到 12 月 28 日 18:00 截止。",
        ),
        row(
            4,
            "msg-4",
            "张老师",
            "2026-12-22T09:02:00+08:00",
            "蓝组请在本周五 17:00 前提交项目报告。",
        ),
        row(
            5,
            "msg-5",
            "张老师",
            "2026-12-23T09:00:00+08:00",
            "蓝组请将报告截止时间改为 12 月 28 日 18:00。",
        ),
    ]
    out = suggest(rows)
    assert len(out) == 1
    assert out[0]["due_at"] == "2026-12-28T18:00:00+08:00"
    assert out[0]["evidence_ids"] == ["msg-1", "msg-2", "msg-5"]
    assert "原通知为 12 月 25 日" in out[0]["reason"]
    assert "前一次截止为 12 月 28 日" not in out[0]["reason"]
    assert "12 月 23 日的通知改期至" not in out[0]["reason"]


def test_cancelled_task_is_not_suggested():
    rows = COURSE_GROUP_ROWS + [
        row(
            6,
            "msg-6",
            "张老师",
            "2026-12-23T10:00:00+08:00",
            "蓝组报告取消，不用交了。",
        )
    ]
    assert suggest(rows) == []

def test_numbered_requests_without_deadline():
    bodies = [
        "请核对课程项目第 0421 号记录的日期和负责人。",
        "第 0422 号记录我已核对，原始照片已归档。",
        "第 0423 号的备注请保留，后续汇总时需要引用。",
    ]
    results = suggest([dict(COURSE_GROUP_ROWS[0], body=body, msg_id=str(i), seq=i)
                       for i, body in enumerate(bodies)])
    assert [item["title"] for item in results] == [
        "核对课程项目第 0421 号记录的日期和负责人", "保留第 0423 号的备注"]
    assert [item["evidence_ids"] for item in results] == [["0"], ["2"]]
    assert all(not item["due_at"] and item["needs_review"] for item in results)


@pytest.mark.parametrize("body", [
    "已经核对完毕。", "无需核对资料。", "请不要再修改报告。", "第 0422 号记录我已核对。",
    "原始照片已归档。", "不用保留原件。", "请勿确认。", "这份资料检查过了吗？",
])
def test_review_status_is_not_an_instruction(body):
    from types import SimpleNamespace
    hint = SimpleNamespace(action="核对", assignee="", location="")
    assert not suggest([dict(COURSE_GROUP_ROWS[0], body=body)], hints={1: hint})


@pytest.mark.parametrize("action", ["核对名单", "保留收据", "检查实验报告", "整理资料",
                                    "修改作业", "确认时间", "汇总名单"])
def test_request_title_keeps_verb(action):
    result = suggest([dict(COURSE_GROUP_ROWS[0], body="请" + action + "。")])
    assert result[0]["title"] == action
