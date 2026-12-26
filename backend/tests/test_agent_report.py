from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from app.agent import workflow
from app.core.timefmt import format_beijing
from app.main import app

TEXT = (
    (Path(__file__).resolve().parents[2] / "tests/chat-demo.txt")
    .read_text(encoding="utf8")
    .strip()
)
TWO_TASKS = (
    "2026-12-21 10:00 | 张老师 | 蓝组请在 12 月 25 日 17:00 前提交项目报告到学习通。\n"
    "2026-12-21 10:10 | 李老师 | 红组请在 12 月 26 日 12:00 前报名答辩。"
)
CHAT = (
    "2026-12-21 09:00 | 小林 | 早上好！\n2026-12-21 09:01 | 小许 | 早，今天阳光真好。"
)
OLD_TASK = "2026-12-21 10:00 | 张老师 | 蓝组请在本周五 17:00 前提交项目报告。"
NEW_RESCHEDULE = "2026-12-22 09:00 | 张老师 | 蓝组报告改到 12 月 28 日 18:00 截止。"


def client_and_kb():
    client = TestClient(app, base_url="http://testserver/api/")
    credentials = {"username": "agent" + uuid4().hex[:12], "password": "mock-12345"}
    assert client.post("auth/register", json=credentials).status_code == 201
    token = client.post("auth/login", json=credentials).json()["data"]["access_token"]
    client.headers["Authorization"] = "Bearer " + token
    kb = client.post("kbs", json={"name": "周报库"}).json()["data"]["kb_id"]
    return client, kb


def import_more(client, kb, source, text):
    response = client.post(
        "chat-imports",
        data={"kb_id": kb, "source_id": source, "text": text},
    )
    assert response.status_code == 202, response.text
    doc = response.json()["data"]
    assert client.get("documents/" + doc["doc_id"]).json()["data"]["status"] == "ready"
    return client.get(
        "chat-messages", params={"kb_id": kb, "source_id": source}
    ).json()["data"]


def import_chat(client, kb, text, name="课程群"):
    source = client.post(
        "message-sources",
        json={"kb_id": kb, "name": name, "kind": "group"},
    ).json()["data"]["source_id"]
    response = client.post(
        "chat-imports",
        data={"kb_id": kb, "source_id": source, "text": text},
    )
    assert response.status_code == 202, response.text
    doc = response.json()["data"]
    ready = client.get("documents/" + doc["doc_id"])
    assert ready.json()["data"]["status"] == "ready"
    rows = client.get(
        "chat-messages", params={"kb_id": kb, "source_id": source}
    ).json()["data"]
    return source, rows


def test_chat_summary_contains_last_notice():
    client, kb = client_and_kb()
    source, _ = import_chat(client, kb, TEXT)
    result = client.post("analyze", json={"kb_id": kb, "source_id": source})
    assert result.status_code == 200, result.text
    data = result.json()["data"]
    assert "模拟" not in data["summary"]
    assert "12 月 28 日" in data["summary"]
    assert data["key_points"]
    assert "最近通知" in data["summary"]

    report = client.post(
        "reports",
        json={"kb_id": kb, "source_id": source, "mode": "local", "topic": "周报"},
    )
    assert report.status_code == 201, report.text
    report_data = report.json()["data"]
    assert "模拟" not in report_data["markdown"]
    assert "12 月 28 日" in report_data["markdown"]
    assert all(
        row["msg_id"] in {item["msg_id"] for item in report_data["sources"]}
        for row in client.get(
            "chat-messages", params={"kb_id": kb, "source_id": source}
        ).json()["data"]
    )


def test_weekly_report_separates_confirmed_and_pending_and_downloads():
    client, kb = client_and_kb()
    source, rows = import_chat(client, kb, TWO_TASKS)
    suggestions = client.post(
        "task-suggestions",
        json={
            "kb_id": kb,
            "source_id": source,
            "msg_ids": [item["msg_id"] for item in rows],
        },
    ).json()["data"]
    assert len(suggestions) == 2
    first = suggestions[0]
    reminder = client.post(
        "reminders",
        json={
            "kb_id": kb,
            "request_id": str(uuid4()),
            "title": first["title"],
            "assignee": first["assignee"],
            "location": first["location"],
            "evidence_ids": first["evidence_ids"],
            "due_at": first["due_at"],
            "remind_at": "2026-12-25T16:00:00+08:00",
            "confirm_past": True,
        },
    )
    assert reminder.status_code == 201, reminder.text

    response = client.post(
        "reports",
        json={"kb_id": kb, "source_id": source, "mode": "local", "topic": "周报"},
    )
    assert response.status_code == 201, response.text
    report = response.json()["data"]
    markdown = report["markdown"]
    assert "## 已确认事项" in markdown
    assert "## 待核实事项" in markdown
    pending_part = markdown.split("## 待核实事项", 1)[1].split("## 参考来源", 1)[0]
    confirmed_part = markdown.split("## 待核实事项", 1)[0]
    assert first["title"] in confirmed_part
    assert first["title"] not in pending_part
    assert suggestions[1]["title"] in pending_part
    source_ids = {item["msg_id"] for item in report["sources"]}
    assert {row["msg_id"] for row in rows} <= source_ids
    download = client.get(f"reports/{report['report_id']}/download")
    assert download.status_code == 200
    assert download.text == markdown


def test_no_task_chat_returns_summary_and_report_without_fake_tasks():
    client, kb = client_and_kb()
    source, _ = import_chat(client, kb, CHAT)
    summary = client.post("analyze", json={"kb_id": kb, "source_id": source})
    assert summary.status_code == 200, summary.text
    assert "未识别到明确待办" in summary.json()["data"]["summary"]
    report = client.post(
        "reports",
        json={"kb_id": kb, "source_id": source, "mode": "local", "topic": "周报"},
    )
    assert report.status_code == 201, report.text
    assert "未识别到待核实事项" in report.json()["data"]["markdown"]
    assert client.get("reminders", params={"kb_id": kb}).json()["data"] == []


def test_invalid_date_in_task_does_not_return_500():
    client, kb = client_and_kb()
    source, rows = import_chat(
        client,
        kb,
        "2026-12-21 10:00 | 张老师 | 蓝组请在 2 月 30 日 18:00 前提交项目报告。",
    )
    response = client.post(
        "task-suggestions",
        json={
            "kb_id": kb,
            "source_id": source,
            "msg_ids": [rows[0]["msg_id"]],
        },
    )
    assert response.status_code == 200, response.text
    suggestion = response.json()["data"][0]
    assert suggestion["due_at"] is None
    assert suggestion["needs_review"] is True
    assert "核对" in suggestion["reason"]


def test_beijing_display_converts_utc():
    assert format_beijing("2026-12-21T02:00:00Z") == "2026-12-21 10:00"


def test_cross_batch_reschedule_and_confirmed_update():
    client, kb = client_and_kb()
    source, rows = import_chat(client, kb, OLD_TASK)
    first = client.post(
        "task-suggestions",
        json={"kb_id": kb, "source_id": source, "msg_ids": [rows[0]["msg_id"]]},
    ).json()["data"][0]
    assert first["due_at"] == "2026-12-25T17:00:00+08:00"
    reminder = client.post(
        "reminders",
        json={
            "kb_id": kb,
            "request_id": str(uuid4()),
            "title": "蓝组报告",
            "assignee": first["assignee"],
            "location": first["location"],
            "evidence_ids": first["evidence_ids"],
            "due_at": "2026-12-25T17:00:00+08:00",
            "remind_at": "2026-12-25T16:00:00+08:00",
            "confirm_past": True,
        },
    )
    assert reminder.status_code == 201, reminder.text
    reminder_id = reminder.json()["data"]["reminder_id"]

    rows = import_more(client, kb, source, NEW_RESCHEDULE)
    new = client.post(
        "task-suggestions",
        json={
            "kb_id": kb,
            "source_id": source,
            "msg_ids": [item["msg_id"] for item in rows],
        },
    ).json()["data"][0]
    assert new["due_at"] == "2026-12-28T18:00:00+08:00"

    report = client.post(
        "reports",
        json={"kb_id": kb, "source_id": source, "mode": "local", "topic": "周报"},
    ).json()["data"]
    markdown = report["markdown"]
    confirmed = markdown.split("## 待核实事项", 1)[0]
    pending = markdown.split("## 待核实事项", 1)[1].split("## 参考来源", 1)[0]
    assert "蓝组报告" in confirmed
    assert "2026-12-25 17:00" in confirmed
    assert "2026-12-28 18:00" in pending

    updated = client.patch(
        "reminders/" + reminder_id,
        json={
            "version": 1,
            "due_at": "2026-12-28T18:00:00+08:00",
            "remind_at": "2026-12-28T17:00:00+08:00",
            "confirm_past": True,
        },
    )
    assert updated.status_code == 200, updated.text
    report2 = client.post(
        "reports",
        json={"kb_id": kb, "source_id": source, "mode": "local", "topic": "周报"},
    ).json()["data"]
    markdown2 = report2["markdown"]
    confirmed2 = markdown2.split("## 待核实事项", 1)[0]
    pending2 = markdown2.split("## 待核实事项", 1)[1].split("## 参考来源", 1)[0]
    assert "蓝组报告" in confirmed2
    assert "2026-12-28 18:00" in confirmed2
    assert "提交项目报告" not in pending2


def test_model_timeout_is_explicit_error_and_creates_no_tasks(monkeypatch):
    client, kb = client_and_kb()
    source, _ = import_chat(client, kb, TEXT)

    def timeout(*args, **kwargs):
        raise TimeoutError("模拟超时")

    monkeypatch.setattr(workflow, "summarize", timeout)
    response = client.post("analyze", json={"kb_id": kb, "source_id": source})
    assert response.status_code == 503, response.text
    assert response.json()["code"] == "MODEL_UNAVAILABLE"
    assert client.get("reminders", params={"kb_id": kb}).json()["data"] == []

    monkeypatch.setattr(workflow, "summarize", workflow.analysis.summarize)
    monkeypatch.setattr(workflow, "render", timeout)
    report = client.post(
        "reports",
        json={"kb_id": kb, "source_id": source, "mode": "local", "topic": "周报"},
    )
    assert report.status_code == 503, report.text
    assert report.json()["code"] == "MODEL_UNAVAILABLE"
    assert client.get("reports", params={"kb_id": kb}).json()["data"] == []


def test_long_report_summarizes_chatter_keeps_requests_and_topic_filename():
    from urllib.parse import unquote

    client, kb = client_and_kb()
    text = "\n".join(
        [
            f"2026-12-20 {i // 60:02d}:{i % 60:02d} | 小林 | 修改版放到共享目录，不用打印。"
            for i in range(101)
        ]
        + [
            "2026-12-21 09:00 | 小许 | 我捡到一个文件夹，里面有社团报名的资料。",
            "2026-12-21 09:01 | 老师 | 请蓝组在明天 16:00 前提交实验报告。",
            "2026-12-21 09:02 | 老师 | 请红组于1月8日前上传修订版。",
        ]
    )
    source, _ = import_chat(client, kb, text)
    topic = "学年总结 / 软件工程.md"
    report = client.post(
        "reports",
        json={"kb_id": kb, "source_id": source, "mode": "local", "topic": topic},
    ).json()["data"]
    md = report["markdown"]
    assert "共 104 条消息" in md and "## 主要讨论" in md
    pending = md.split("## 待核实事项")[1].split("## 参考来源")[0]
    assert "蓝组" in pending and "16:00" in pending and "红组" in pending
    assert "共享目录" not in pending and "捡到" not in pending
    assert "未明确" not in md and 0 < len(report["sources"]) < 12
    assert all(
        s["ref"] == i and f"[{i}]" in md.split("## 参考来源")[0]
        for i, s in enumerate(report["sources"], 1)
    )
    response = client.get(f"reports/{report['report_id']}/download")
    assert response.text == md
    assert unquote(response.headers["content-disposition"]).endswith(
        "学年总结 _ 软件工程.md"
    )
    assert client.get("reminders", params={"kb_id": kb}).json()["data"] == []


def test_md_names_safe_and_single_extension():
    from urllib.parse import unquote
    from app.agent.report_digest import download_headers

    for topic, expected in [
        ("六千条消息一年总结", "六千条消息一年总结.md"),
        ("abc.MD.md", "abc.md"),
        ("CON", "_CON.md"),
        ("..", "报告.md"),
        ("一:二?\n", "一_二__.md"),
    ]:
        header = download_headers(topic)["Content-Disposition"]
        assert unquote(header.split("UTF-8''")[1]) == expected


def test_long_report_handles_feedback_without_mutating_legacy_or_confirmed():
    from app.agent.report_digest import digest
    from app.agent.reports import readable_report, render
    from app.agent.suggestions import suggest

    rows = [
        dict(
            msg_id=str(i),
            sender="张老师",
            sent_at=f"2026-12-01T{i // 60:02d}:{i % 60:02d}:00+08:00",
            body="收到",
        )
        for i in range(103)
    ]
    rows[0]["body"] = "蓝组请在明天15:00前提交作业。"
    rows[1]["body"] = "收到，蓝组已交。"
    rows[2]["body"] = "红组请在明天16:00前提交报告。"
    sources = [
        dict(type="chat", source="测试群", ref=i + 1, excerpt=r["body"], **r)
        for i, r in enumerate(rows)
    ]
    pending = suggest(rows)
    md = render("学期总结", sources, rows, [], pending)
    record = dict(sources=sources, topic="学期总结", markdown=md)
    compact = readable_report(record)
    assert record["markdown"] == md and "进展反馈" in compact["markdown"]
    items = compact["markdown"].split("## 待核实事项")[1].split("## 参考来源")[0]
    assert "红组" in items and "蓝组" not in items
    confirmed = [dict(pending[-1], status="completed")]
    assert "状态：已完成" in digest("总结", sources, rows, confirmed, [])["markdown"]
    assert (
        readable_report(dict(record, markdown=md + "备注"))["markdown"] == md + "备注"
    )
