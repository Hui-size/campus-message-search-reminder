"""聊天解析与分块的边界自测（卢梓铭 / feature/documents）。"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.contracts import ContractError
from app.documents.chat_chunker import (
    ChatChunkConfig,
    excerpts_for_sender,
    plan_chat_chunks,
)
from app.documents.parsers.chat import parse_chat

SHANGHAI = timezone(timedelta(hours=8))
COURSE = (
    Path(__file__).resolve().parents[2] / "tests" / "chat-demo.txt"
).read_text("utf8").strip("\n")
BAD = (
    "2026-12-21 09:00 | 张老师 | 这是第一条有效消息。\n"
    "2026-02-30 09:01 | 张老师 | 这个日期不存在。"
)


def msg(
    seq: int,
    sender: str,
    body: str,
    *,
    minute: int = 0,
    msg_id: str | None = None,
    user_id: str = "user-1",
    kb_id: str = "kb-1",
    source_id: str = "source-1",
    doc_id: str = "doc-1",
):
    return {
        "seq": seq,
        "sender": sender,
        "sent_at": datetime(2026, 12, 21, 10, 0, tzinfo=SHANGHAI)
        + timedelta(minutes=minute),
        "body": body,
        "user_id": user_id,
        "kb_id": kb_id,
        "source_id": source_id,
        "doc_id": doc_id,
        "msg_id": msg_id or f"msg-{seq}",
    }


def test_course_group_parses_in_order():
    rows = parse_chat(COURSE)
    assert [row["seq"] for row in rows] == [1, 2, 3, 4, 5]
    assert [row["sender"] for row in rows] == [
        "张老师",
        "林同学",
        "张老师",
        "张老师",
        "林同学",
    ]
    assert rows[0]["body"] == "蓝组请在本周五 17:00 前提交项目报告。"
    assert rows[3]["sent_at"] == datetime(2026, 12, 22, 9, 0, tzinfo=SHANGHAI)
    assert all(row["sent_at"].utcoffset() == timedelta(hours=8) for row in rows)


def test_bad_line_reports_line_and_reason():
    with pytest.raises(ContractError) as exc:
        parse_chat(BAD)
    assert exc.value.code == "VALIDATION_ERROR"
    assert "第 2 行" in exc.value.message
    assert "日期" in exc.value.message


def test_bom_and_crlf_do_not_change_messages():
    rows = parse_chat(COURSE)
    assert parse_chat("\ufeff" + COURSE) == rows
    assert parse_chat(COURSE.replace("\n", "\r\n")) == rows


def test_pipe_in_body_and_multiline_continuation():
    rows = parse_chat("2026-12-23 09:00 | 李 | a|b\n补充")
    assert len(rows) == 1
    assert rows[0]["body"] == "a|b\n补充"


def test_empty_sender_rejected_with_line_number():
    with pytest.raises(ContractError) as exc:
        parse_chat("2026-12-21 09:00 |  | 你好")
    assert exc.value.code == "VALIDATION_ERROR"
    assert "第 1 行" in exc.value.message
    assert "发送人" in exc.value.message


def test_repeated_short_replies_are_both_kept():
    rows = parse_chat(
        "2026-12-21 09:00 | 张老师 | 收到\n"
        "2026-12-21 09:01 | 林同学 | 收到"
    )
    assert [row["body"] for row in rows] == ["收到", "收到"]
    assert [row["seq"] for row in rows] == [1, 2]


def test_empty_chat_rejected():
    with pytest.raises(ContractError) as exc:
        parse_chat("\n\n")
    assert exc.value.code == "EMPTY_FILE"


def test_plan_sorts_and_copies_caller_scope():
    rows = [
        msg(2, "李", "后", minute=2, msg_id="m2"),
        msg(1, "张", "先", minute=1, msg_id="m1"),
    ]
    plan = plan_chat_chunks(rows, source_name="课程群")
    assert len(plan) == 1
    assert [item.msg_id for item in plan[0].messages] == ["m1", "m2"]
    assert [item.position for item in plan[0].messages] == [0, 1]
    assert plan[0].user_id == "user-1"
    assert plan[0].kb_id == "kb-1"
    assert plan[0].source_id == "source-1"
    assert plan[0].doc_id == "doc-1"
    assert plan[0].source == "课程群"


@pytest.mark.parametrize("field", ["user_id", "kb_id", "source_id", "doc_id"])
def test_plan_rejects_cross_scope_batches(field):
    other = msg(2, "李", "二", minute=1, msg_id="m2")
    other[field] = "other"
    with pytest.raises(ContractError) as exc:
        plan_chat_chunks([msg(1, "张", "一", msg_id="m1"), other], source_name="群")
    assert exc.value.code == "SCOPE_MISMATCH"


def test_plan_rejects_duplicate_msg_id():
    with pytest.raises(ContractError) as exc:
        plan_chat_chunks(
            [
                msg(1, "张", "一", msg_id="same"),
                msg(2, "李", "二", minute=1, msg_id="same"),
            ],
            source_name="群",
        )
    assert exc.value.code == "DUPLICATE_MESSAGE"


def test_long_message_is_split_without_overlap():
    body = "字" * 500 + "尾"
    plan = plan_chat_chunks(
        [msg(1, "张老师", body, msg_id="m-long")],
        source_name="课程群",
        config=ChatChunkConfig(max_chars=500, max_messages=8, gap_seconds=None),
    )
    assert len(plan) == 2
    assert [len(chunk.messages) for chunk in plan] == [1, 1]
    assert [chunk.messages[0].msg_id for chunk in plan] == ["m-long", "m-long"]
    assert [chunk.messages[0].position for chunk in plan] == [0, 0]
    assert [chunk.messages[0].body_start for chunk in plan] == [0, 500]
    assert [chunk.messages[0].body_end for chunk in plan] == [500, 501]
    assert "".join(chunk.messages[0].excerpt for chunk in plan) == body
    assert plan[0].text == "字" * 500
    assert plan[1].text == "尾"
    assert plan[0].chunk_key != plan[1].chunk_key


def test_shared_chunk_keeps_independent_excerpts():
    rows = [
        msg(1, "张老师", "蓝组交报告", minute=0, msg_id="m1"),
        msg(2, "林同学", "收到", minute=1, msg_id="m2"),
        msg(3, "张老师", "改到28日", minute=2, msg_id="m3"),
    ]
    plan = plan_chat_chunks(rows, source_name="课程群")
    assert len(plan) == 1
    chunk = plan[0]
    assert [item.position for item in chunk.messages] == [0, 1, 2]
    assert [item.excerpt for item in chunk.messages] == [
        "蓝组交报告",
        "收到",
        "改到28日",
    ]
    assert excerpts_for_sender(chunk, "张老师") == ["蓝组交报告", "改到28日"]
    assert "收到" not in excerpts_for_sender(chunk, "张老师")


def test_time_gap_starts_a_new_chunk():
    rows = [
        msg(1, "张", "一", minute=0),
        msg(2, "张", "二", minute=5),
        msg(3, "张", "三", minute=60),
    ]
    plan = plan_chat_chunks(
        rows,
        source_name="群",
        config=ChatChunkConfig(max_chars=500, max_messages=8, gap_seconds=30 * 60),
    )
    assert [len(chunk.messages) for chunk in plan] == [2, 1]


def test_max_chars_and_max_messages_are_respected():
    rows = [msg(index, "张", str(index) * 4, minute=index) for index in range(1, 6)]
    plan = plan_chat_chunks(
        rows,
        source_name="群",
        config=ChatChunkConfig(max_chars=10, max_messages=2, gap_seconds=None),
    )
    assert [len(chunk.messages) for chunk in plan] == [2, 2, 1]
    for chunk in plan:
        assert len(chunk.messages) <= 2
        assert len(chunk.text) <= 10


def test_long_message_is_not_mixed_with_short_messages():
    long = msg(1, "张", "x" * 501, msg_id="m-long")
    short = msg(2, "李", "短", minute=1)
    plan = plan_chat_chunks(
        [long, short],
        source_name="群",
        config=ChatChunkConfig(max_chars=500, max_messages=8, gap_seconds=None),
    )
    assert len(plan) == 3
    assert all(
        len(chunk.messages) == 1
        for chunk in plan
        if any(item.is_partial for item in chunk.messages)
    )
    assert [item.msg_id for item in plan[-1].messages] == ["msg-2"]


def test_plan_and_chunk_keys_are_deterministic():
    rows = [msg(1, "张", "一"), msg(2, "李", "二", minute=1)]
    first = plan_chat_chunks(rows, source_name="群")
    second = plan_chat_chunks(rows, source_name="群")
    assert first == second
    assert [chunk.chunk_key for chunk in first] == [
        chunk.chunk_key for chunk in second
    ]
    assert all(len(chunk.chunk_key) == 64 for chunk in first)


def test_empty_input_returns_empty_plan():
    assert plan_chat_chunks([], source_name="群") == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_chars": 0},
        {"max_messages": 0},
        {"gap_seconds": -1},
        {"separator": ""},
    ],
)
def test_invalid_chunk_config_rejected(kwargs):
    with pytest.raises(ValueError):
        ChatChunkConfig(**kwargs)


def test_naive_datetime_rejected():
    row = msg(1, "张", "一")
    row["sent_at"] = datetime(2026, 12, 21, 10, 0)
    with pytest.raises(ContractError) as exc:
        plan_chat_chunks([row], source_name="群")
    assert exc.value.code == "INVALID_MESSAGE"


def test_empty_body_rejected():
    with pytest.raises(ContractError) as exc:
        plan_chat_chunks([msg(1, "张", "   ")], source_name="群")
    assert exc.value.code == "INVALID_MESSAGE"

def test_chunk_offsets_locate_each_excerpt():
    rows = [
        msg(1, "张老师", "蓝组交报告", minute=0, msg_id="m1"),
        msg(2, "林同学", "收到", minute=1, msg_id="m2"),
        msg(3, "张老师", "改到28日", minute=2, msg_id="m3"),
    ]
    chunk = plan_chat_chunks(rows, source_name="课程群")[0]
    for item in chunk.messages:
        assert chunk.text[item.chunk_start : item.chunk_end] == item.excerpt
    assert [item.chunk_start for item in chunk.messages] == [0, 6, 9]
    assert [item.chunk_end for item in chunk.messages] == [5, 8, 14]

    long_body = "字" * 500 + "尾"
    long_plan = plan_chat_chunks(
        [msg(1, "张老师", long_body, msg_id="m-long")],
        source_name="课程群",
        config=ChatChunkConfig(max_chars=500, max_messages=8, gap_seconds=None),
    )
    for chunk in long_plan:
        item = chunk.messages[0]
        assert chunk.text[item.chunk_start : item.chunk_end] == item.excerpt
        assert item.chunk_start == 0 and item.chunk_end == len(item.excerpt)


def test_chat_text_over_2_mib_is_rejected():
    from uuid import uuid4

    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app, base_url="http://testserver/api/")
    credentials = {"username": "qa" + uuid4().hex[:12], "password": "mock-12345"}
    assert client.post("auth/register", json=credentials).status_code == 201
    token = client.post("auth/login", json=credentials).json()["data"]["access_token"]
    client.headers["Authorization"] = "Bearer " + token
    kb = client.post("kbs", json={"name": "课程"}).json()["data"]["kb_id"]
    source = client.post(
        "message-sources", json={"kb_id": kb, "name": "课程群", "kind": "group"}
    ).json()["data"]["source_id"]
    oversized = (
        "2026-12-21 09:00 | 张 | " + "a" * (2 * 1024 * 1024)
    ).encode("utf8")
    response = client.post(
        "chat-imports",
        data={"kb_id": kb, "source_id": source},
        files={"file": ("big.txt", oversized)},
    )
    assert response.status_code == 413
    assert response.json()["code"] == "FILE_TOO_LARGE"


def test_chat_import_returns_422_for_bad_record_and_missing_time():
    from uuid import uuid4

    from fastapi.testclient import TestClient

    from app.main import app

    client = TestClient(app, base_url="http://testserver/api/")
    credentials = {"username": "qa" + uuid4().hex[:12], "password": "mock-12345"}
    assert client.post("auth/register", json=credentials).status_code == 201
    token = client.post("auth/login", json=credentials).json()["data"]["access_token"]
    client.headers["Authorization"] = "Bearer " + token
    kb = client.post("kbs", json={"name": "课程"}).json()["data"]["kb_id"]
    source = client.post(
        "message-sources", json={"kb_id": kb, "name": "课程群", "kind": "group"}
    ).json()["data"]["source_id"]
    prefix = "2026-12-21 09:00 | 张老师 | 请提交实验报告\n"
    cases = [
        (
            prefix + "2026-12-21 09:01 | 李老师",
            "应为 时间 | 发送人 | 正文",
        ),
        (
            prefix + "2026-12-21 09:xx | 李老师 | 明天开会",
            "时间格式",
        ),
        (
            prefix + "2026-12-21 0901 | 李老师 | 明天开会",
            "时间格式",
        ),
        (
            prefix + "2026-12-21 09.01 | 李老师 | 明天开会",
            "时间格式",
        ),
        (
            prefix + "2026-12-21 09 | 李老师 | 明天开会",
            "时间格式",
        ),
        (
            prefix + "2026-12-21 09:0O | 李老师 | 明天开会",
            "时间格式",
        ),
        (
            prefix + "2026-12-21 09:ab | 李老师 | 明天开会",
            "时间格式",
        ),
        (
            prefix + "| 李老师 | 明天下午开会",
            "缺少发送时间",
        ),
    ]
    for text, reason in cases:
        response = client.post(
            "chat-imports",
            data={"kb_id": kb, "source_id": source, "text": text},
        )
        assert response.status_code == 422, response.text
        payload = response.json()
        assert payload["code"] == "VALIDATION_ERROR"
        assert "第 2 行" in payload["message"]
        assert reason in payload["message"]
    assert client.get(
        "chat-messages", params={"kb_id": kb, "source_id": source}
    ).json()["data"] == []
    assert client.get("documents", params={"kb_id": kb}).json()["data"] == []


def test_first_line_without_time_reports_line_one():
    with pytest.raises(ContractError) as exc:
        parse_chat("| 张老师 | 缺少时间的正文")
    assert exc.value.code == "VALIDATION_ERROR"
    assert "第 1 行" in exc.value.message
    assert "缺少发送时间" in exc.value.message


@pytest.mark.parametrize(
    "line",
    [
        "| 张老师 | 正文",
        "未知 | 张老师 | 正文",
        "时间未知 | 张老师 | 正文",
        "无效时间 | 新同学 | 不能并入上一条消息",
        "时间无效 | 张老师 | 正文",
        "-- | 张老师 | 正文",
        "N/A | 张老师 | 正文",
    ],
)
def test_untimed_record_after_valid_message_rejected(line):
    text = "2026-12-21 09:00 | 张老师 | 第一条\n" + line
    with pytest.raises(ContractError) as exc:
        parse_chat(text)
    assert exc.value.code == "VALIDATION_ERROR"
    assert "第 2 行" in exc.value.message
    assert "缺少发送时间" in exc.value.message


@pytest.mark.parametrize(
    ("bad_line", "reason"),
    [
        (
            "2026-12-21 09:01 | 李老师",
            "应为 时间 | 发送人 | 正文",
        ),
        (
            "2026-12-21 09:xx | 李老师 | 明天开会",
            "时间格式",
        ),
        (
            "2026-12-21 0901 | 李老师 | 明天开会",
            "时间格式",
        ),
        (
            "2026-12-21 09.01 | 李老师 | 明天开会",
            "时间格式",
        ),
        (
            "2026-12-21 09 | 李老师 | 明天开会",
            "时间格式",
        ),
        (
            "2026-12-21 09:0O | 李老师 | 明天开会",
            "时间格式",
        ),
        (
            "2026-12-21 09:ab | 李老师 | 明天开会",
            "时间格式",
        ),
    ],
)
def test_malformed_record_is_not_swallowed_as_continuation(bad_line, reason):
    text = (
        "2026-12-21 09:00 | 张老师 | 请提交实验报告\n"
        + bad_line
    )
    with pytest.raises(ContractError) as exc:
        parse_chat(text)
    assert exc.value.code == "VALIDATION_ERROR"
    assert "第 2 行" in exc.value.message
    assert reason in exc.value.message


def test_table_like_continuation_is_not_treated_as_untimed_record():
    rows = parse_chat(
        "2026-12-23 09:00 | 张老师 | 汇总：\n"
        "| 项目 | 说明 |\n"
        "| 截止 | 28 日 |"
    )
    assert len(rows) == 1
    assert rows[0]["body"] == "汇总：\n| 项目 | 说明 |\n| 截止 | 28 日 |"


def test_markdown_table_with_three_columns_is_preserved():
    rows = parse_chat(
        "2026-12-23 09:00 | 张老师 | 汇总：\n"
        "| 事项 | 日期 | 负责人 |\n"
        "| --- | --- | --- |\n"
        "| 实验报告 | 28 日 | 王五 |"
    )
    assert len(rows) == 1
    assert rows[0]["body"] == (
        "汇总：\n"
        "| 事项 | 日期 | 负责人 |\n"
        "| --- | --- | --- |\n"
        "| 实验报告 | 28 日 | 王五 |"
    )


def test_explicit_time_placeholder_with_new_sender_rejected():
    with pytest.raises(ContractError) as exc:
        parse_chat("2026-12-23 09:00 | 李 | 原消息\n未知 | 王五 | 第二条")
    assert exc.value.code == "VALIDATION_ERROR"
    assert "第 2 行" in exc.value.message
    assert "缺少发送时间" in exc.value.message


def test_empty_time_with_new_sender_is_rejected():
    with pytest.raises(ContractError) as exc:
        parse_chat(
            "2026-12-23 09:00 | 李 | 原消息\n| 王五 | 续文"
        )
    assert exc.value.code == "VALIDATION_ERROR"
    assert "第 2 行" in exc.value.message
    assert "缺少发送时间" in exc.value.message


def test_many_continuation_lines_stay_with_the_same_message():
    rows = parse_chat(
        "2026-12-23 09:00 | 李 | 第一行\n"
        "第二行\n"
        "\n"
        "第四行 | 保留竖线"
    )
    assert len(rows) == 1
    assert rows[0]["body"] == "第一行\n第二行\n\n第四行 | 保留竖线"


def test_year_prefixed_continuation_without_pipes_is_preserved():
    rows = parse_chat(
        "2026-12-23 09:00 | 李 | 提醒：\n"
        "2026年12月28日前提交纸质材料。\n"
        "2026-12-29 之前完成电子版 | 负责人：王五"
    )
    assert len(rows) == 1
    assert rows[0]["body"] == (
        "提醒：\n"
        "2026年12月28日前提交纸质材料。\n"
        "2026-12-29 之前完成电子版 | 负责人：王五"
    )


@pytest.mark.parametrize(
    "stamp",
    ["2026/12/23 09:00", "2026年12月23日 09:00"],
)
def test_nonstandard_date_still_reports_time_format_error(stamp):
    with pytest.raises(ContractError) as exc:
        parse_chat(stamp + " | 张 | 正文")
    assert exc.value.code == "VALIDATION_ERROR"
    assert "第 1 行" in exc.value.message
    assert "时间格式" in exc.value.message


def test_year_prefixed_text_with_pipes_is_still_continuation():
    rows = parse_chat(
        "2026-12-23 09:00 | 李 | 提醒：\n"
        "2026-12-28 提交材料 | 负责人：王五 | 备注：纸质版"
    )
    assert len(rows) == 1
    assert rows[0]["body"] == (
        "提醒：\n2026-12-28 提交材料 | 负责人：王五 | 备注：纸质版"
    )


def test_year_prefixed_numeric_text_is_still_continuation():
    rows = parse_chat(
        "2026-12-23 09:00 | 李 | 提醒：\n"
        "2026-12-28 3日内提交材料 | 负责人：王五 | 备注：纸质版"
    )
    assert len(rows) == 1
    assert rows[0]["body"] == (
        "提醒：\n2026-12-28 3日内提交材料 | 负责人：王五 | 备注：纸质版"
    )


def test_year_prefixed_continuation_followed_by_valid_record():
    rows = parse_chat(
        "2026-12-23 09:00 | 李 | 提醒：\n"
        "2026年12月28日前提交。\n"
        "2026-12-23 10:00 | 王 | 收到"
    )
    assert [row["sender"] for row in rows] == ["李", "王"]
    assert rows[0]["body"] == "提醒：\n2026年12月28日前提交。"


def test_date_only_reports_time_format_error():
    with pytest.raises(ContractError) as exc:
        parse_chat("2026-12-23 | 张 | 正文")
    assert exc.value.code == "VALIDATION_ERROR"
    assert "第 1 行" in exc.value.message
    assert "时间格式" in exc.value.message


def test_import_retry_delete_and_a9_evidence_expiry(monkeypatch):
    """文档模块配合服务层的接入验收：失败可重试、删除后不可召回、旧证据失效。"""

    from unittest.mock import Mock

    from app.core.config import uid
    from app.services.workspace import Workspace

    w = Workspace("documents-a9")
    kb = uid()
    w.repo.kbs[kb] = {}
    scope = w.repo.scope(kb)
    source = w.inbox.create(kb, "课程群", "group", "Asia/Shanghai")["source_id"]
    write = Mock(
        side_effect=[ContractError("INDEX_UNAVAILABLE", "写入失败"), 2]
    )
    monkeypatch.setattr(w.rag, "index_documents", write)

    with pytest.raises(ContractError) as exc:
        w.import_chat(kb, source, COURSE)
    assert exc.value.code == "INDEX_UNAVAILABLE"
    doc = next(iter(w.repo.docs.values()))
    assert doc["status"] == "failed" and doc["error_code"] == "INDEX_UNAVAILABLE"
    assert w.inbox.select(scope, {"source_id": source}) == []

    w.index_chat(doc["doc_id"])
    assert doc["status"] == "ready"
    rows = w.inbox.select(scope, {"source_id": source})
    assert len(rows) == 5
    assert write.call_args_list[0].args[1] == write.call_args_list[1].args[1]

    msg_id = rows[0]["msg_id"]
    assert w.inbox.evidence(kb, [msg_id], source)
    w.remove(doc["doc_id"])
    assert w.inbox.select(scope, {"source_id": source}) == []
    assert w.rag.retrieve(scope, "蓝组报告", filters={"source_id": source}) == []
    with pytest.raises(ContractError) as exc:
        w.inbox.evidence(kb, [msg_id], source, confirming=True)
    assert exc.value.code == "EVIDENCE_EXPIRED"
