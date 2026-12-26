"""Offline user phrasing matrix and end-to-end evidence tests."""

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.core.config import uid
from app.core.timefmt import BEIJING, format_beijing
from app.rag.chat_query import clarify, interpret, narrow
from app.rag.qa import prepare_answer
from app.services.workspace import Workspace


def plan(text, *questions):
    recent = [{"role": "user", "content": q} for q in questions]
    return interpret(
        text, recent, {"唐宁", "叶青", "张老师"}, datetime(2026, 12, 26, tzinfo=BEIJING)
    )


@pytest.mark.parametrize(
    "text,kind",
    [
        ("我想知道2017年的发送的信息", "overview"),
        ("麻烦帮我查一下唐宁在2017年都说了些什么", "overview"),
        ("二零一七年群里聊过什么？", "overview"),
        ("2017年张老师和唐宁分别说了些什么", "overview"),
        ("整理一下去年的群聊情况", "summary"),
        ("概括这周的聊天内容", "summary"),
        ("2017年谁说话最多？", "ranking"),
        ("2017年发言最多的是谁", "ranking"),
        ("谁的消息多", "ranking"),
        ("群里一共有几个人说过话？", "people"),
        ("有谁发过消息", "people"),
        ("谁提到了唐宁", "people"),
        ("2017年唐宁说了几条消息", "count"),
        ("统计去年包含“报告”的消息数量", "count"),
        ("2017年哪个月消息最多", "monthly"),
        ("按月统计2017年每月的消息数量", "monthly"),
        ("2017年和2018年分别有多少条消息", "compare"),
        ("上个月和这个月哪个消息更多", "compare"),
        ("唐宁最后一次发言是什么时候", "last"),
        ("最新五条消息", "last"),
        ("群里的第一条消息是谁发的", "first"),
        ("找出关于报告的消息", "keyword"),
        ("张老师布置了哪些作业？", ""),
        ("今天要交什么", ""),
        ("张老师的报告什么时候截止", ""),
        ("关于答辩的具体要求是什么", ""),
        ("蓝组报告交到哪里？", ""),
    ],
)
def test_phrasing(text, kind):
    assert plan(text).kind == kind


@pytest.mark.parametrize(
    "text,start,end",
    [
        ("2017年", "2017-01-01", "2018-01-01"),
        ("去年", "2025-01-01", "2026-01-01"),
        ("上个月", "2026-11-01", "2026-12-01"),
        ("昨天", "2026-12-25", "2026-12-26"),
        ("本周", "2026-12-21", "2026-12-28"),
        ("上周五", "2026-12-18", "2026-12-19"),
        ("近七天", "2026-12-20", "2026-12-27"),
        ("2017年上半年", "2017-01-01", "2017-07-01"),
        ("2017年第四季度", "2017-10-01", "2018-01-01"),
        ("2017年1月到3月", "2017-01-01", "2017-04-01"),
        ("2017年5月1日到3日", "2017-05-01", "2017-05-04"),
        ("２０１７年３月", "2017-03-01", "2017-04-01"),
        ("2017-2018年", "2017-01-01", "2019-01-01"),
        ("2017/12/31至2018/01/01", "2017-12-31", "2018-01-02"),
        ("2024.02.29", "2024-02-29", "2024-03-01"),
    ],
)
def test_calendar(text, start, end):
    result = plan(text + "的消息")
    assert result.window.start.date().isoformat() == start
    assert result.window.end.date().isoformat() == end


def test_constraints_and_context():
    for q in ("2017年2月29日", "2019年到2017年", "最近0条消息"):
        assert plan(q).error
    assert plan("昨天截止的作业").window is None
    assert plan("2017年1月1日到期的任务").window is None
    assert plan("提到过张老师的消息").senders == ()
    assert plan("谁提到了唐宁").keyword == "唐宁"
    result = plan("那叶青呢", "唐宁2017年有多少条消息", "那2018年呢")
    assert (
        result.window.start.year == 2018
        and result.senders == ("叶青",)
        and result.kind == "count"
    )
    assert plan("那三月份呢", "2017年谁最活跃").window.start.year == 2017
    assert plan("谁发言最多", "2017年唐宁说了什么").window is None
    assert plan("最近五条消息").limit == 5
    lookup = plan("2017年叶青说了什么")
    narrow({"source_id": uid(), "sender": "唐宁"}, lookup)
    assert lookup.error


@pytest.fixture
def conversation():
    w = Workspace("offline")
    kb = uid()
    w.repo.kbs[kb] = {}
    scope = w.repo.scope(kb)
    source = w.inbox.create(kb, "课堂", "group", "Asia/Shanghai")["source_id"]
    other = w.inbox.create(kb, "其他", "group", "Asia/Shanghai")["source_id"]
    w.import_chat(
        kb,
        source,
        "\n".join(
            [
                "2016-12-31 23:59 | 唐宁 | 去年记录",
                "2017-01-01 00:00 | 唐宁 | 今天报名",
                "2017-01-01 11:00 | 叶青 | 唐宁提到的报告发了吗",
                "2017-01-02 10:00 | 唐宁 | 答辩时间还没确定",
                "2017-02-28 12:00 | 唐宁 | " + "甲" * 550 + "报告",
                "2018-01-01 00:00 | 叶青 | 新年记录",
            ]
        ),
    )
    w.import_chat(kb, other, "2017-01-01 00:00 | 唐宁 | 禁止混入")

    def ask(q, prior=None):
        async def run():
            recent = [{"role": "user", "content": prior}] if prior else []
            evidence, stream = await prepare_answer(
                w, w.inbox, scope, q, recent, {"source_id": source}, "local"
            )
            text = "".join([part async for part in stream])
            assert "禁止混入" not in text
            assert all(c["source_id"] == source for c in evidence["sources"])
            return text, evidence["sources"]

        return asyncio.run(run())

    return ask


def test_stats_and_evidence(conversation):
    ask = conversation
    text, refs = ask("2017年谁发言最多")
    assert "唐宁 3 条" in text and "叶青 1 条" in text
    assert {r["sender"] for r in refs} == {"唐宁", "叶青"}
    text, refs = ask("2017年谁提到了唐宁")
    assert [r["sender"] for r in refs] == ["叶青"]
    text, refs = ask("2017年包含“报告”的消息")
    assert len(refs) == 2 and all("报告" in r["excerpt"] for r in refs)
    assert "共有 4 条" in ask("2017年有几条消息")[0]
    assert ask("2017年第二条消息")[1][0]["sender"] == "叶青"
    assert "没有对应序号" in ask("2017年的第20条消息")[0]
    assert ask("2017年倒数第二条消息")[1][0]["sender"] == "唐宁"
    assert "叶青" in ask("谁提到了唐宁")[0]
    assert "去年记录" in ask("2017年以前的消息")[0]
    assert "共有 1 条" in ask("2017年以后的消息")[0]
    text, refs = ask("2017年最后两条消息")
    assert [format_beijing(c["sent_at"])[:10] for c in refs] == [
        "2017-01-02",
        "2017-02-28",
    ]
    assert "2017-01 3 条" in ask("2017年按月统计消息数量")[0]
    text, refs = ask("2017年和2018年分别有多少条消息")
    assert "共有 4 条" in text and "共有 1 条" in text
    assert [r["ref"] for r in refs] == list(range(1, len(refs) + 1))
    assert "叶青共发了 1 条" in ask("那叶青呢", "唐宁2017年发了多少条")[0]


@pytest.mark.parametrize(
    "raw,kind",
    [
        ('{"kind":"ranking","limit":5}', "ranking"),
        ('{"kind":"count","source_id":"other"}', ""),
        ('{"kind":"delete"}', ""),
        ('{"kind":"overview","limit":100000}', ""),
        ("invalid", ""),
    ],
)
def test_cloud_intent_is_read_only(raw, kind):
    async def stream(prompt):
        assert "其他群的内容" not in prompt
        yield raw

    result = plan("群里的话痨冠军花落谁家")
    asyncio.run(
        clarify(SimpleNamespace(stream=stream), "群里的话痨冠军花落谁家", result)
    )
    assert result.kind == kind


@pytest.mark.parametrize(
    "expr", ["上午十点半之后", "10:30以后", "10时30分后", "10:30到11:30", "上午十一点"]
)
def test_clock_ranges(conversation, expr):
    _, refs = conversation(f"2017年1月1日{expr}有多少条消息")
    assert [r["sender"] for r in refs] == ["叶青"]


def test_operations(conversation):
    assert (
        "叶青（1 条）"
        in conversation("2017年发言最少的人是谁")[0].splitlines()[1].split("、")[0]
    )
    assert (
        "1 条"
        in conversation("2017年1月1日至2日唐宁平均每天发了几条消息")[0].splitlines()[1]
    )
    assert "1 条" in conversation("那二月份呢", "2017年唐宁有多少条消息")[0]
    assert plan("那三月份呢", "2017年谁最活跃").kind == "ranking"
    assert plan("昨天25:30之后发的消息").error
    assert plan("明天下午三点截止的作业").window is None


def test_rank_direction_and_limit(conversation):
    text, refs = conversation("2017年发言量倒数第一名")
    assert "叶青 1 条" in text and len(refs) == 1
    assert "唐宁 3 条" in conversation("2017年消息数量前1名")[0]


@pytest.mark.parametrize(
    "q",
    [
        "2024年6月1日上午八点零三分到八点零九分",
        "2024/06/01 08:03-08:09",
        "2024-06-01T08:03至08:09",
    ],
)
def test_exact_minutes(q):
    w = plan(q + "有多少条消息").window
    assert w.start.isoformat() == "2024-06-01T08:03:00+08:00"
    assert w.end.isoformat() == "2024-06-01T08:10:00+08:00"


def test_day_context_and_limits():
    q = plan("那下午两点以后呢", "昨天唐宁发了几条消息")
    assert q.kind == "count" and q.senders == ("唐宁",)
    assert q.window.start.isoformat() == "2026-12-25T14:00:01+08:00"
    assert plan("2019年谁说话最少").ascending
    assert plan("昨天14:30至12:00有多少条消息").error
    assert plan("昨天15:70有几条消息").error
    assert plan("昨天晚上的消息").window.start.hour == 18
