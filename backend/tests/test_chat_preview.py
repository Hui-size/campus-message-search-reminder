import asyncio
from pathlib import Path
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.api.chat_preview import assisted
from app.contracts import ContractError
from app.documents.parsers.chat_preview import recognize
from app.main import create_app
from test_persistent import Api, account, settings


def parse(text, ext="txt"):
    return recognize(text.encode(), ext, date(2026, 12, 21))


@pytest.mark.parametrize("header", [
    "张老师 2026年12月20日 下午2:03:12",
    "2026/12/20 14:03:59 张老师",
    "2026-12-20 14:03 | 张老师 | 请交报告",
    "[2026.12.20 14:03] 张老师：请交报告",
    "昨天 14:03\n张老师:",
    "张老师 12月20日 14:03",
])
def test_variations(header):
    row, = parse(header + ("" if "报告" in header else "\n请交报告"))
    assert (row["date"], row["time"], row["sender"], row["body"]) == (
        "2026-12-20", "14:03", "张老师", "请交报告")


def test_qq_and_wechat():
    rows = parse("消息对象: 课程群\n------\n2026-12-20 14:03:59 【群主】小张(12345)\n通知\n"
                 "提交方式：学习通\nhttps://example.org\n\n小刘：收到\n小李: 好")
    assert [r["sender"] for r in rows] == ["【群主】小张(12345)", "小刘", "小李"]
    assert rows[0]["body"] == "通知\n提交方式：学习通\nhttps://example.org"
    assert rows[1]["time"] == ""
    assert parse("小王：收到")[0]["date"] == ""
    assert parse("无格式正文")[0]["sender"] == ""


def test_tables():
    assert parse('发送人,日期,时间,内容\n甲,2026/12/21,9:00,"第一行,\n第二行"', "csv")[0]["body"] == "第一行,\n第二行"
    assert parse('{"messages":[{"name":"A","text":"B","sent_at":"2026-12-21T09:05:00"}]}', "json")[0]["time"] == "09:05"
    data = Path(__file__).with_name("fixtures").joinpath("chat-preview.xlsx").read_bytes()
    assert recognize(data, "xlsx")[0]["body"] == "收到"


@pytest.mark.parametrize("text,ext", [("{}", "json"), ("a,b\n1,2", "csv"), ("bad", "xlsx"),
    ("2026-02-30 10:00 王\n错", "txt"), ("王 25:70\n错", "txt"), ("", "txt")])
def test_invalid(text, ext):
    with pytest.raises(ContractError):
        parse(text, ext)


def test_ai_grounding():
    class Provider:
        async def stream(self, prompt):
            yield '[[1,"张老师","","收到"]]'

    assert asyncio.run(assisted("张老师 >> 收到", Provider()))[0]["body"] == "收到"
    with pytest.raises(ContractError):
        asyncio.run(assisted("李老师 >> 收到", Provider()))


def test_preview_is_transient(tmp_path):
    with TestClient(create_app(settings=settings(tmp_path))) as client:
        api = Api(client)
        files = dict(file=("chat.txt", "甲：你好".encode()))
        api.call("POST", "chat-preview", 401, files=files)
        account(api)
        api.call("POST", "chat-preview", 403, files=files, data={"assist": "yes"})
        assert api.call("POST", "chat-preview", files=files)[0]["sender"] == "甲"
        assert api.call("GET", "kbs") == []


def test_split_nickname_and_clock():
    rows = parse("小王\n10:00\n大家好\n小张\n10:01\n你好")
    assert [(r["sender"], r["time"], r["body"]) for r in rows] == [
        ("小王", "10:00", "大家好"), ("小张", "10:01", "你好")]
    assert parse("昨天 9:30\n小明\n收到")[0]["sender"] == "小明"


def test_time_in_message_body():
    row, = parse("张老师 10:00\n明天下午 3:00 交报告\n16:00 开会")
    assert row["body"] == "明天下午 3:00 交报告\n16:00 开会"
    assert parse("张老师：请于 14:00 完成作业")[0]["body"] == "请于 14:00 完成作业"
    assert parse("张老师 10:30 交作业")[0]["body"] == "交作业"


def test_preview_size_and_consent(tmp_path):
    with TestClient(create_app(settings=settings(tmp_path))) as client:
        api = Api(client)
        account(api)
        api.call("POST", "chat-preview", 422, files={"file": ("chat.txt", b"a" * (2 * 1024**2 + 1))})
        api.call("POST", "chat-preview", 422, files={"file": ("chat.txt", b"hello")},
                 data={"assist": "yes"}, headers={"X-Cloud-Consent": "allow"})


def test_wechat_multiline_and_shared_date():
    rows = parse("以下是群聊的聊天记录\n2026年12月20日\n小张 9:01\n作业如下\n1：提交文档\n小王 9:02\n好")
    assert len(rows) == 2
    assert rows[0]["body"] == "作业如下\n1：提交文档"
    assert rows[1]["date"] == "2026-12-20"


@pytest.mark.parametrize("deadline", ["16:30", "19:00", "9:05", "16：30", "19:00:05"])
def test_split_nickname_preserves_deadline_in_body(deadline):
    body = f"对，请你在2027年1月5日{deadline}前把这两本书还到图书馆一楼。"
    rows = parse(f"赵晨\n08:42\n哪两本？\n许宁\n08:43\n{body}\n赵晨\n08:44\n好")
    assert [(r["sender"], r["time"], r["body"]) for r in rows] == [
        ("赵晨", "08:42", "哪两本？"), ("许宁", "08:43", body), ("赵晨", "08:44", "好")
    ]
    assert all(not r["date"] for r in rows)


def test_label_and_embedded_clock_are_distinct():
    rows = parse("小明：收到\n请大家在2027年1月6日19:00到研讨室。\n小王:16:30可以吗？")
    assert [(r["sender"], r["body"]) for r in rows] == [
        ("小明", "收到\n请大家在2027年1月6日19:00到研讨室。"), ("小王", "16:30可以吗？")
    ]
    assert parse("昨天 9:30\n小明\n请在16:30前还书")[0]["sender"] == "小明"
    assert parse("小明\n08:40\n16:30前还书")[0]["body"] == "16:30前还书"
