from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from app.agent import workflow
from app.agent.timefmt import format_beijing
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
    "2026-12-21 09:00 | 小林 | 早上好！\n"
    "2026-12-21 09:01 | 小许 | 早，今天阳光真好。"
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
