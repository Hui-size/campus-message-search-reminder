from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from test_persistent import Api, account, settings


@pytest.mark.parametrize("mode", ["mock", "sqlite"])
def test_delete_only_selected_completed(tmp_path, mode):
    app = create_app("mock") if mode == "mock" else create_app(settings=settings(tmp_path))
    with TestClient(app) as client:
        api = Api(client)
        _, token = account(api)
        call = api.call
        kb, other = [call("POST", "kbs", 201, json={"name": name})["kb_id"]
                     for name in ("甲", "乙")]

        evidence = {}
        for k in (kb, other):
            source = call("POST", "message-sources", 201, json=dict(
                kb_id=k, name="通知", kind="group"))
            scope = dict(kb_id=k, source_id=source["source_id"])
            call("POST", "chat-imports", 202, data=dict(
                scope, text="2026-12-25 10:00 | 老师 | 提交作业"))
            evidence[k] = call("GET", "chat-messages", params=scope)[0]["msg_id"]

        def add(k, status="completed"):
            data = dict(kb_id=k, title="作业", request_id=str(uuid4()), evidence_ids=[evidence[k]],
                        due_at="2099-12-28T18:00:00+08:00", remind_at="2099-12-28T17:00:00+08:00")
            rid = call("POST", "reminders", 201, json=data)["reminder_id"]
            if status != "pending":
                call("PATCH", "reminders/" + rid, json=dict(version=1, status=status))
            return rid

        def remove(ids, status=200):
            return call("POST", "reminders/delete-completed", status,
                        json=dict(kb_id=kb, reminder_ids=ids))

        def remaining(k):
            return {r["reminder_id"] for r in call("GET", "reminders?kb_id=" + k)}

        a, b, c, foreign = add(kb), add(kb), add(kb), add(other)
        pending, cancelled = add(kb, "pending"), add(kb, "cancelled")
        remove([], 422)
        remove([a, a], 422)
        remove([a, pending], 409)
        remove([a, cancelled], 409)
        remove([a, foreign], 404)
        account(api)
        remove([a], 404)
        client.headers["Authorization"] = "Bearer " + token
        assert remaining(kb) == {a, b, c, pending, cancelled}
        remove([a])
        remove([b, a], 404)
        assert remaining(kb) == {b, c, pending, cancelled}
        remove([b, c])
        assert remaining(kb) == {pending, cancelled}
        assert remaining(other) == {foreign}
