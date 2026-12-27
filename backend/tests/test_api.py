import json
from uuid import uuid4
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate
from app.main import app
from app.core.config import SPEC


def test_contract():
    validate(SPEC)
    seen = set()
    client = TestClient(app)

    def call(method, path, status=200, **kwargs):
        response = client.request(method, "/api/" + path, **kwargs)
        assert response.status_code == status, response.text
        pattern = response.request.url.path
        for part in pattern.split("/"):
            if len(part) == 36:
                prefix = pattern.split(part)[0]
                pattern = next(
                    k
                    for k in SPEC["paths"]
                    if k.startswith(prefix + "{") and k.count("/") == pattern.count("/")
                )
                break
        seen.add((method.lower(), pattern))
        operation = SPEC["paths"][pattern][method.lower()]
        media = response.headers["content-type"].split(";")[0]
        schema = operation["responses"].get(
            str(status), operation["responses"]["default"]
        )["content"][media]["schema"]
        result = response.json() if media == "application/json" else response.text

        def check(s, value):
            Draft202012Validator(
                {"components": SPEC["components"], "allOf": [s]},
                format_checker=FormatChecker(),
            ).validate(value)

        check(schema, result)
        if media == "text/event-stream":
            events = []
            for frame in result.strip().split("\n\n"):
                name, line = frame.splitlines()
                name = name[7:]
                check(SPEC["x-sse-events"][name], json.loads(line[6:]))
                events.append(name)
            assert events[-2:] == ["sources", "done"]
        return result["data"] if status < 300 and isinstance(result, dict) else result

    def account():
        creds = dict(username=str(uuid4()), password="example123")
        call("POST", "auth/register", 201, json=creds)
        token = call("POST", "auth/login", json=creds)["access_token"]
        client.headers["Authorization"] = "Bearer " + token
        assert call("GET", "auth/me")["username"] == creds["username"]

    call("GET", "auth/me", 401)
    account()
    call("POST", "media-preview?ext=png", 422, content=b"broken")
    call("POST", "chat-preview", files={"file": ("chat.txt", "甲：你好".encode())})
    original = client.headers["Authorization"]
    k = call("POST", "kbs", 201, json={"name": "课程"})["kb_id"]
    assert call("GET", "kbs")[0] == call("GET", "kbs/" + k)

    def upload(name, content, status=202):
        return call(
            "POST",
            "documents",
            status,
            data={"kb_id": k},
            files={"file": (name, content)},
        )

    d = upload("a.txt", "独有样本")["doc_id"]
    upload("b.md", "独有样本", 409)
    upload("c.exe", "wrong", 415)
    bad = upload("b.pdf", "bad")["doc_id"]
    call("POST", f"documents/{bad}/retry", 202)
    assert call("GET", "documents/" + bad)["status"] == "failed"
    assert len(call("GET", "documents?kb_id=" + k)) == 2
    data = dict(kb_id=k, doc_id=d)
    assert "独有样本" in call("POST", "analyze", json=data)["summary"]
    c = call("POST", "chat/conversations", 201, json=dict(kb_id=k, title="第一轮"))[
        "conversation_id"
    ]
    call("GET", "chat/conversations?kb_id=" + k)
    chat = dict(kb_id=k, conversation_id=c, question="测试", mode="hybrid")
    assert "独有样本" in call("POST", "chat/stream", json=chat)
    history = f"chat/conversations/{c}/messages"
    assert len(call("GET", history)[1]["sources"]) == 2
    report = call(
        "POST", "reports", 201, json=dict(kb_id=k, mode="local", topic="记录")
    )
    path = "reports/" + report["report_id"]
    assert call("GET", path) == call("GET", "reports?kb_id=" + k)[0]
    assert call("GET", path + "/download") == report["markdown"]
    src = call(
        "POST", "message-sources", 201, json=dict(kb_id=k, name="课程群", kind="group")
    )
    assert call("GET", "message-sources?kb_id=" + k)[0]["source_id"] == src["source_id"]
    source_url = "message-sources/" + src["source_id"]
    kb_query = "?kb_id=" + k
    assert call("PATCH", source_url + kb_query, json={"name": "新群名"})["name"] == "新群名"
    scope = dict(kb_id=k, source_id=src["source_id"])
    query = "?kb_id=" + k + "&source_id=" + src["source_id"]
    batch = call(
        "POST",
        "chat-imports",
        202,
        data=dict(
            scope,
            text="2026-12-21 10:00 | 老师 | 提交报告\n2026-12-21 10:01 | 学生 | 无关内容",
        ),
    )
    rows = call("GET", "chat-messages" + query)
    msg = rows[0]["msg_id"]
    ctx = call("GET", "chat-messages/" + msg + "/context" + query)
    assert ctx["focus_id"] == msg and ctx["messages"] == rows
    selection = dict(scope, msg_ids=[msg])
    suggestion = call("POST", "task-suggestions", json=selection)[0]
    assert suggestion["evidence_ids"] == [msg]
    payload = dict(
        kb_id=k,
        title=suggestion["title"],
        request_id=str(uuid4()),
        evidence_ids=[msg],
        due_at="2099-12-28T18:00:00+08:00",
        remind_at="2099-12-28T17:00:00+08:00",
    )
    task = call("POST", "reminders", 201, json=payload)
    assert call("POST", "reminders", json=payload) == task
    assert call("GET", "reminders?kb_id=" + k) == [task]
    assert call("GET", "reminders?kb_id=" + k + "&end_at=2099-12-28T10:00:00Z") == []
    call(
        "PATCH",
        "reminders/" + task["reminder_id"],
        json=dict(version=1, status="completed"),
    )
    call("POST", "task-suggestions", 422, json=dict(scope, msg_ids=[msg, msg]))
    call("POST", "analyze", 422, json=dict(scope, doc_id=d))
    assert call("POST", "analyze", json=scope)["source_id"] == src["source_id"]
    assert (
        call("POST", "reports", 201, json=dict(scope, mode="local", topic="周报"))[
            "sources"
        ][0]["type"]
        == "chat"
    )
    filters = dict(source_id=src["source_id"], sender="老师")
    restricted = dict(chat, filters=filters, mode="local", question="报告")
    result = call("POST", "chat/stream", json=restricted)
    assert msg in result and "无关内容" not in result and "独有样本" not in result
    call("POST", "chat/stream", 422, json=dict(restricted, mode="hybrid"))
    call("POST", "chat/stream", 422, json=dict(restricted, filters={}))
    empty = call(
        "POST",
        "chat/stream",
        json=dict(restricted, filters=dict(filters, sender="未知")),
    )
    assert "没有找到" in empty and msg not in empty and "独有样本" not in empty
    call("DELETE", "documents/" + batch["doc_id"])
    assert call("GET", "reminders?kb_id=" + k)[0]["source_missing"]
    assert "提交报告" not in json.dumps(call("GET", history), ensure_ascii=False)
    assert call("GET", "reports?kb_id=" + k)[0]["warnings"] == ["SOURCE_DELETED"]
    account()
    for url in [path, path + "/download", history, "documents/" + d, "kbs/" + k]:
        call("GET", url, 404)
    call("POST", "analyze", 404, json=data)
    call("POST", "chat/stream", 404, json=chat)
    client.headers["Authorization"] = original
    call("DELETE", "documents/" + d)
    chat["mode"] = "local"
    assert "独有样本" not in call("POST", "chat/stream", json=chat)
    call("POST", "reminders/delete-completed",
         json=dict(kb_id=k, reminder_ids=[task["reminder_id"]]))
    assert not call("GET", "reminders?kb_id=" + k)
    call("DELETE", source_url + "/messages" + kb_query)
    call("DELETE", source_url + kb_query)
    call("DELETE", "chat/conversations/" + chat["conversation_id"])
    call("GET", history, 404)
    call("DELETE", "kbs/" + k)
    assert not call("GET", "kbs")
    assert seen == {
        (method, path) for path, methods in SPEC["paths"].items() for method in methods
    }
