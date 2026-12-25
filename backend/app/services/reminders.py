"""用户工作区内的临时待办。由调用方提供时钟，便于验证到期边界。"""

from app.core.config import uid
from app.db.memory import require


class Reminders:
    def __init__(self, inbox):
        self.inbox = inbox
        self.items = {}
        self.requests = {}

    def present(self, item, clock):
        active = item["status"] == "pending"
        return dict(
            item,
            is_due=active and clock >= item["remind_at"],
            overdue=active and clock > item["due_at"],
            source_missing=any(
                i not in self.inbox.messages for i in item["evidence_ids"]
            ),
        )

    def check(self, data, clock, confirmed):
        require(
            data["remind_at"] <= data["due_at"],
            "VALIDATION_ERROR",
            "提醒不能晚于截止时间",
        )
        require(
            confirmed or data["due_at"] >= clock,
            "VALIDATION_ERROR",
            "截止时间已过，请再次确认",
        )

    def create(self, data, clock):
        confirmed = data.pop("confirm_past", False)
        key = data["request_id"]
        self.inbox.repo.scope(data["kb_id"])
        if key in self.requests:
            original, rid = self.requests[key]
            require(data == original, "REQUEST_CONFLICT", "确认编号已使用")
            return self.present(self.items[rid], clock), False
        self.inbox.evidence(data["kb_id"], data["evidence_ids"], confirming=True)
        self.check(data, clock, confirmed)
        rid = uid()
        item = dict(data, reminder_id=rid, status="pending", version=1, read_at=None)
        self.requests[key] = (data, rid)
        self.items[rid] = item
        return self.present(item, clock), True

    def update(self, rid, patch, clock):
        item = self.items.get(rid)
        require(item)
        require(
            patch.pop("version") == item["version"],
            "VERSION_CONFLICT",
            "待办已更新，请刷新",
        )
        require(item["status"] == "pending", "STATUS_CONFLICT", "该待办已结束")
        confirmed = patch.pop("confirm_past", False)
        read = patch.pop("read", False)
        require(read or patch, "VALIDATION_ERROR", "缺少修改字段")
        changed = dict(item, **patch, version=item["version"] + 1)
        if any(changed[k] != item[k] for k in ("due_at", "remind_at")):
            self.check(changed, clock, confirmed)
            changed["read_at"] = None
        elif read:
            require(clock >= item["remind_at"], "VALIDATION_ERROR", "尚未到提醒时间")
            changed["read_at"] = clock
        self.items[rid] = changed
        return self.present(changed, clock)

    def delete_completed(self, kb_id, reminder_ids):
        self.inbox.repo.scope(kb_id)
        for rid in reminder_ids:
            item = self.items.get(rid)
            require(item and item["kb_id"] == kb_id)
            require(item["status"] == "completed", "STATUS_CONFLICT", "只能删除已完成的待办")
        for rid in reminder_ids:
            del self.requests[self.items.pop(rid)["request_id"]]
        return {"deleted": True}

    def clear(self, kb):
        for rid, item in list(self.items.items()):
            if item["kb_id"] == kb:
                del self.requests[item["request_id"]]
                del self.items[rid]
