"""Task amendment regression tests using synthetic messages and provider responses."""
import asyncio
import json

import pytest

from app.agent.suggestions import suggest
from test_agent_intelligence import Provider, agent, rows


@pytest.mark.parametrize("change", [
    "策划书改到2027年1月8日15:00，原来的1月7日中午不用交了。",
    "原定1月7日12:00的安排作废；策划书调整至2027年1月8日15:00。",
    "策划书改为2027年1月8日15:00\n原截止时间取消。",
    "策划书从2027年1月7日12:00推迟到2027年1月8日15:00。",
])
def test_new_deadline_supersedes_old(change):
    data = rows("请在2027年1月7日12:00前把策划书发到群里。", change)
    task, = suggest(data)
    assert task["title"] == "发送策划书"
    assert task["due_at"] == "2027-01-08T15:00:00+08:00"
    assert task["evidence_ids"] == ["msg-1", "msg-2"]
    assert "改期" in task["reason"]


def test_two_updates_and_cancel_with_another_live_task():
    data = rows("请明天10:00参加设计讲座", "请明天11:00参加社团培训",
                "设计讲座调整到后天12:00", "设计讲座改到2027年1月9日14:00")
    lecture, training = suggest(data)
    assert lecture["due_at"] == "2027-01-09T14:00:00+08:00"
    assert lecture["evidence_ids"] == ["msg-1", "msg-3", "msg-4"]
    assert training["evidence_ids"] == ["msg-2"]
    data.append(dict(data[-1], body="取消设计讲座，新时间待定。", msg_id="last", seq=5))
    cancelled = []
    assert suggest(data, cancelled=cancelled) == [training]
    assert cancelled == [["msg-1", "msg-3", "msg-4", "last"]]


@pytest.mark.parametrize("notice", ["运动会取消。", "培训不会取消。", "培训取消了吗？"])
def test_unrelated_negative_or_question_does_not_cancel(notice):
    data = rows("请明天09:00参加入职培训", notice)
    assert suggest(data) == suggest(data[:1])


def test_same_name_different_groups_and_sender():
    data = rows("蓝组请明天09:00参加学术讲座", "红组请明天10:00参加学术讲座",
                "蓝组学术讲座取消", "红组学术讲座取消")
    data[-1]["sender"] = "其他人"
    remaining, = suggest(data)
    assert remaining["evidence_ids"] == ["msg-2"]


def test_status_and_actual_request():
    data = rows("大家好，报名通道已开放。", "提交报告的入口已经开启。",
                "报名通道已开放，请在明天10:00前报名答辩。")
    item, = suggest(data)
    assert item["evidence_ids"] == ["msg-3"]


def test_venue_is_not_action():
    item, = suggest(rows("请明天09:00到实验中心A203签到。"))
    assert item["title"] == "到实验中心A203签到"
    assert item["location"] == "实验中心A203"


def test_source_object_and_abbreviated_model_action():
    data = rows("请把修剪好的录音传到共享盘", "请把现场的照片发给负责人")
    tasks = [dict(ref=i, action=a, location="", assignee="")
             for i, a in enumerate(("传录音", "发照片"), 1)]
    provider = Provider(json.dumps(dict(tasks=tasks, points=[])))
    items, warning = asyncio.run(agent(data, provider).extract(data))
    assert not warning
    assert [t["title"] for t in items] == ["上传修剪好的录音", "发送现场的照片"]


def test_explicit_recipient_in_same_source_with_missing_model_task():
    data = rows("请方晴在明天12:00前把排班表发到群里。", "等一下，能推迟吗？",
                "排班表改到后天18:30，原来的时间作废。", "小周，请把文档发给方晴。")
    data[1]["sender"] = "方晴"
    reply = dict(ref=4, action="发给方晴", assignee="小周", location="")
    service = agent(data, Provider(json.dumps(dict(tasks=[reply], points=[]))))
    tasks, warning = asyncio.run(service.extract(data))
    assert not warning
    first, second = tasks
    assert first["assignee"] == "方晴"
    assert first["due_at"] == "2026-12-23T18:30:00+08:00"
    assert first["evidence_ids"] == ["msg-1", "msg-3"]
    assert second["assignee"] == "小周"
    data[1]["source_id"] = "elsewhere"
    assert not suggest(data)[0]["assignee"]
