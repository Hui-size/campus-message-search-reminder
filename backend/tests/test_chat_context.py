import asyncio

import pytest

from app.contracts import ContractError
from app.core.config import uid
from app.rag.qa import prepare_answer
from app.services.workspace import Workspace


def room(group, lines):
    w = Workspace("offline")
    kb = uid()
    w.repo.kbs[kb] = {}
    scope = w.repo.scope(kb)
    source = w.inbox.create(kb, group, "group", "Asia/Shanghai")["source_id"]
    w.import_chat(kb, source, "\n".join(lines))
    other = w.inbox.create(kb, "无关群", "group", "Asia/Shanghai")["source_id"]
    w.import_chat(
        kb, other, "2024-03-01 08:00 | 顾云 | 春季采风改到西门。考试定在8月1日。"
    )

    def ask(q, prior=""):
        async def run():
            history = [{"role": "user", "content": prior}] if prior else []
            evidence, stream = await prepare_answer(
                w, w.inbox, scope, q, history, {"source_id": source}, "local"
            )
            assert all(s["source_id"] == source for s in evidence["sources"])
            return "".join([s async for s in stream])

        return asyncio.run(run())

    def report(topic):
        draft = asyncio.run(
            w.agent.build_report(scope, topic, "local", {"source_id": source})
        )
        assert all(s["source_id"] == source for s in draft["sources"])
        return draft["markdown"].split("## 参考来源")[0]

    return ask, report


PHOTO = [
    "2023-12-31 09:00 | 顾岚 | 去年活动结束。",
    "2024-03-01 09:00 | 顾岚 | 春季采风定在3月8日早上八点，北门集合。",
    "2024-03-01 10:00 | 蒋宇 | 我带相机。",
    "2024-03-02 11:00 | 顾岚 | 春季采风改到3月10日早上九点，南门集合。",
    "2024-04-05 11:00 | 顾岚 | 摄影展作品请交到社团邮箱。",
]


def test_alias_and_history():
    ask, report = room("山野摄影社", PHOTO)
    assert "3 条" in ask("小顾那年说了啥？", "2024年群里聊过什么")
    assert "具体年份" in ask("小顾那年说了啥？")
    assert "3 条" in report("顾同学2024年发言总结")
    assert (
        "南门"
        in ask("上次提到的那个活动后来怎么样了？", "外拍什么时候集合？").splitlines()[0]
    )
    body = report("外拍日程调整")
    assert "北门" in body and "南门" in body
    assert "北门" not in body.split("## 待核实事项")[-1]
    assert "西门" not in body


def test_ambiguous():
    ask, report = room("社团", PHOTO + ["2024-03-01 10:30 | 顾雨 | 还有名额吗？"])
    assert "多位" in ask("小顾发了几条？")
    with pytest.raises(ContractError, match="多位"):
        report("小顾发言汇总")
    assert "4 条" in ask("顾岚发了几条？")


@pytest.mark.parametrize(
    "group,topic,word,detail",
    [
        ("运维群", "回滚", "版本回退", "稳定版"),
        ("社区群", "停水", "暂停供水", "东区"),
        ("家庭群", "聚餐", "家宴", "桂花厅"),
        ("家长群", "接娃", "接孩子", "校门口"),
        ("行政群", "报销", "报账", "财务室"),
        ("志愿服务群", "排班", "轮班", "周三"),
        ("物业群", "快递", "包裹", "前台"),
    ],
)
def test_related(group, topic, word, detail):
    ask, report = room(
        group,
        [
            f"2024-06-01 10:00 | 孙欣 | {word}安排在{detail}。",
            "2024-06-03 11:00 | 何安 | 讨论一件无关的事情。",
        ],
    )
    assert detail in ask(topic + "怎么安排的？")
    assert detail in report(topic + "安排汇总")
    assert detail not in ask(f"包含“{topic}”的消息有几条")


def test_event_relative_range():
    data = [
        "2024-06-01 08:00 | 方老师 | 期末考试定在6月10日。",
        "2024-06-06 08:00 | 方老师 | 范围外。",
        "2024-06-07 08:00 | 陈杨 | 整理笔记。",
        "2024-06-09 23:59 | 方老师 | 带准考证。",
        "2024-06-10 08:00 | 陈杨 | 已经到场。",
    ]
    ask, report = room("备考群", data)
    for body in (ask("考试前几天群里聊了什么？"), report("考试前三天聊天总结")):
        assert (
            "准考证" in body
            and "整理笔记" in body
            and "范围外" not in body
            and "已经到场" not in body
        )
    assert "已经到场" in ask("考试当天有谁发言？")
    ask, report = room(
        "复试群", data + ["2024-06-11 08:00 | 方老师 | 下一场考试定在6月20日。"]
    )
    assert "无法唯一" in ask("考试前几天聊了什么")
    with pytest.raises(ContractError, match="无法唯一"):
        report("考试前几天总结")


def test_new_domain_model_cannot_change_scope():
    from app.agent.report_scope import plan_report

    rows = [
        {
            "sender": "江平",
            "sent_at": "2025-03-01T09:00:00+08:00",
            "body": "提单定在周二签发。",
        },
        {
            "sender": "何佳",
            "sent_at": "2024-03-01T09:00:00+08:00",
            "body": "货代定在周三见面。",
        },
    ]

    class Model:
        async def stream(self, prompt):
            assert "提单" in prompt and "货代" not in prompt
            yield '["货代","提单","查无此词"]'

    result = asyncio.run(plan_report(Model(), "2025年海运单据安排", rows, "航运"))
    assert result.rows == rows[:1] and result.keys == ("提单",)
    assert "提单" in result.note


def test_quoted_terms_and_alias_follow_up():
    ask, _ = room("摄影", PHOTO)
    assert "2 条" in ask("关于外拍的消息有几条")
    assert "2 条" in ask("那一共多少条？", "关于外拍的消息有哪些？")
    assert "3 条" in ask("小顾那年说了什么？", "2024年3月发了多少条？")
    assert "具体日期" in ask("那天有几条", "2024年发了多少条？")
    assert "没有包含" in ask("包含“那年”的消息有几条")


def test_latest_confirmation_beats_older_change():
    ask, report = room(
        "摄影", PHOTO + ["2024-04-06 11:00 | 顾岚 | 春季采风最终在新区南门集合。"]
    )
    assert "新区南门" in ask("采风最终在哪集合？").splitlines()[0]
    assert (
        "新区南门"
        in report("采风最新安排").split("## 最新变更与确认")[1].split("##")[0]
    )


def test_unclear_event_is_not_assumed():
    ask, report = room(
        "公司",
        [
            "2024-12-12 11:00 | 童然 | 年会定在明年1月5日。",
            "2025-01-05 08:00 | 叶平 | 穿正装。",
        ],
    )
    assert "穿正装" in report("年会当天消息")
    assert "穿正装" in ask("年会那天聊了什么？")
    ask, _ = room(
        "邻里",
        [
            "2025-01-01 08:00 | 韩雨 | 聚餐定在1月5日。",
            "2025-01-02 08:00 | 韩雨 | 聚餐取消。",
        ],
    )
    assert "无法唯一" in ask("聚餐当天有哪些消息？")
