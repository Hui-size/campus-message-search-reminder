"""Offline acceptance for grounded model output, calendar rules and recovery."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from app.agent.intelligence import FALLBACK, LIMIT
from app.agent.analysis import summarize_chat
from app.agent.suggestions import suggest
from app.agent.workflow import AgentService
from app.contracts import ContractError

SCOPE = {"user_id": "user", "kb_id": "kb"}
FILTERS = {"source_id": "source"}


def rows(*texts):
    return [
        dict(SCOPE, **FILTERS, doc_id="doc", msg_id=f"msg-{i}", sender="老师",
             sent_at="2026-12-20T16:05:00Z", seq=i, body=text)
        for i, text in enumerate(texts, 1)
    ]


@pytest.mark.parametrize(("expression", "expected"), [
    ("今天下午三点半", "2026-12-21T15:30:00+08:00"),
    ("明晚八点", "2026-12-22T20:00:00+08:00"),
    ("后天中午一点二十分", "2026-12-23T13:20:00+08:00"),
    ("下周五上午9点", "2027-01-01T09:00:00+08:00"),
    ("2027年1月2号下午2：30", "2027-01-02T14:30:00+08:00"),
    ("1月3号凌晨十二点", "2027-01-03T00:00:00+08:00"),
    ("周五十点", "2026-12-25T10:00:00+08:00"),
    ("下周", None),
    ("明天25点", None),
    ("2027年2月29日中午12点", None),
    ("明天上午十点或后天下午四点", None),
])
def test_beijing_deadline(expression, expected):
    item, = suggest(rows(f"蓝组请在{expression}前提交项目报告。"))
    assert item["due_at"] == expected
    assert item["needs_review"] and item["remind_at"] is None


def test_conflicting_deadlines_require_explicit_change():
    texts = ["蓝组明天上午九点提交报告", "蓝组后天下午三点提交报告"]
    item, = suggest(rows(*texts))
    assert item["due_at"] is None and "冲突" in item["reason"]
    item, = suggest(rows(*texts, "蓝组报告调整为本周五下午四点"))
    assert item["due_at"] == "2026-12-25T16:00:00+08:00"
    assert len(item["evidence_ids"]) == 3


def test_reschedule_summary_describes_evidence_without_guessing_confirmation():
    data = rows("蓝组请在本周五 17:00 前提交项目报告。", "蓝组报告改到 12 月 28 日 18:00 截止。")
    summary = summarize_chat(data)
    point = summary["key_points"][0]
    assert "12 月 25 日 17:00" in point and "12 月 28 日 18:00" in point
    assert "确认" not in point
    assert suggest(data)[0]["needs_review"] is True


def test_vague_resubmission_clears_old_deadline_without_inventing_a_time():
    notice = "蓝组项目报告下周再交，地点为综合楼709室。"
    for data in (rows(notice), rows("蓝组明天上午九点提交项目报告", notice)):
        item, = suggest(data)
        assert item["title"] == "提交项目报告" and item["assignee"] == "蓝组"
        assert item["location"] == "综合楼709室"
        assert item["needs_review"] and item["due_at"] is None
        assert item["evidence_ids"] == [row["msg_id"] for row in data]
    assert suggest(rows("蓝组下周再交流。", "报告下周再交？")) == []


def test_different_sender_cannot_silently_change_or_cancel():
    data = rows("蓝组明天上午九点提交报告", "蓝组报告改到后天下午三点")
    data[1]["sender"] = "其他同学"
    original, amendment = suggest(data)
    assert original["evidence_ids"] == ["msg-1"]
    assert amendment["due_at"] is None and "核对" in amendment["reason"]
    data[1]["body"] = "蓝组报告取消"
    assert suggest(data) == [original]


def test_local_attachment_report_if_search_and_generation_unavailable(monkeypatch):
    def unavailable(*args):
        raise ContractError("MODEL_UNAVAILABLE", "private")

    def local(chunks, topic, *, chat):
        assert topic == "教材" and chat
        return ["cid"]

    monkeypatch.setattr("app.rag.retrieval.lexical.bm25", local)
    repo = SimpleNamespace(ready_chunks=lambda scope: [
        dict(chunk_id="cid", doc_id="doc", page=1, source="教材.pdf", text="教材领取安排")
    ])
    service = AgentService(SimpleNamespace(retrieve=unavailable), repo,
                           provider=Provider(TimeoutError()))
    draft = asyncio.run(service.build_report(SCOPE, "教材", "local"))
    assert len(draft["warnings"]) == 2
    assert "教材领取安排" in draft["markdown"] and "private" not in draft["markdown"]


def test_channel_and_cancellation_do_not_mutate_others():
    original = "蓝组明天上午9点提交报告；红组后天上午10点报名答辩"
    blue, red = suggest(rows(original, "蓝组报告提交方式改为邮件"))
    assert blue["location"] == "邮件" and blue["due_at"].endswith("09:00:00+08:00")
    assert red["location"] == "" and red["evidence_ids"] == ["msg-1"]
    assert suggest(rows(original, "蓝组报告无需提交")) == [red]


def test_ambiguous_update_does_not_overwrite_either_deadline():
    items = suggest(rows("蓝组明天10点提交项目报告", "蓝组明天11点提交实验报告",
                         "蓝组报告改到后天12点"))
    assert [item["due_at"][11:16] for item in items[:2]] == ["10:00", "11:00"]
    assert items[2]["due_at"] is None and "自动匹配" in items[2]["reason"]


class Provider:
    def __init__(self, result):
        self.result = result
        self.prompts = []

    async def stream(self, prompt):
        self.prompts.append(prompt)
        if isinstance(self.result, Exception):
            raise self.result
        yield self.result[:7]
        yield self.result[7:]


def agent(data, provider):
    reader = SimpleNamespace(
        select=lambda scope, filters: data,
        candidates=lambda scope, filters: [
            ({}, dict(type="chat", ref=i, msg_id=r["msg_id"], source="课程",
                      excerpt=r["body"], sender=r["sender"], sent_at=r["sent_at"]))
            for i, r in enumerate(data, 1)
        ],
    )
    return AgentService(None, None, reader, provider=provider)


def test_model_discovers_new_action_without_leaking_ids():
    data = rows("小林明天下午三点半到档案室核验材料。")
    assert suggest(data) == []
    provider = Provider(json.dumps(dict(
        tasks=[dict(ref=1, action="核验材料", assignee="小林", location="档案室")],
        points=[dict(text="小林需要核验材料", refs=[1])],
    )))
    service = agent(data, provider)
    tasks, warning = asyncio.run(service.extract(data))
    item, = tasks
    assert not warning and item["title"] == "核验材料"
    assert item["due_at"] == "2026-12-22T15:30:00+08:00"
    assert item["assignee"] == "小林" and item["location"] == "档案室"
    assert item["evidence_ids"] == ["msg-1"] and item["needs_review"]
    summary = asyncio.run(service.analyze_chat(SCOPE, FILTERS))
    assert "小林需要核验材料[1]" in summary["summary"]
    report = asyncio.run(service.build_report(SCOPE, "课程", "local", FILTERS))
    assert "小林需要核验材料[1]" in report["markdown"] and not report["warnings"]
    assert all("msg-1" not in prompt and "2026-12-21 00:05" in prompt for prompt in provider.prompts)


@pytest.mark.parametrize("failure", [
    TimeoutError(), ContractError("MODEL_UNAVAILABLE", "private content"), "not json", "",
    '{"tasks":[{"ref":55,"action":"提交报告","assignee":"","location":""}],"points":[]}',
    '{"tasks":[{"ref":1,"action":"虚构任务","assignee":"","location":""}],"points":[]}',
    '{"tasks":[],"points":[{"text":"报告截止时间99:99","refs":[1]}]}',
])
def test_model_failure_still_returns_rules(failure):
    data = rows("蓝组明天下午四点提交报告")
    service = agent(data, Provider(failure))
    items, _ = asyncio.run(service.extract(data))
    assert items[0]["due_at"] == "2026-12-22T16:00:00+08:00"
    summary = asyncio.run(service.analyze_chat(SCOPE, FILTERS))
    assert FALLBACK in summary["key_points"] and "99:99" not in summary["summary"]
    draft = asyncio.run(service.build_report(SCOPE, "课程", "local", FILTERS))
    assert draft["warnings"] == [FALLBACK] and "待核实事项" in draft["markdown"]
    assert "99:99" not in draft["markdown"] and "private content" not in str(draft)


def test_oversize_never_calls_cloud_or_loses_last_update():
    data = rows("蓝组明天10点提交报告", "字" * 10001, "蓝组报告延期，时间待定")
    provider = Provider("")
    items, warning = asyncio.run(agent(data, provider).extract(data))
    assert not provider.prompts and warning == LIMIT
    assert items[0]["due_at"] is None and "失效" in items[0]["reason"]


def test_cancelled_notice_only_prompts_review_of_existing_reminder():
    data = rows("蓝组明天10点提交报告", "蓝组报告取消")
    saved = dict(title="报告", status="pending", evidence_ids=["msg-1"])
    pending = agent(data, None)._pending(data, [saved])
    assert len(pending) == 1 and "手动取消" in pending[0]["reason"]
    assert pending[0]["evidence_ids"] == ["msg-1", "msg-2"]
    assert saved["status"] == "pending" and suggest(data) == []
