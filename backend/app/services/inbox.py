"""模拟导入和会话读取。原消息与 AI 会话、普通附件索引隔离。"""

from datetime import datetime
from hashlib import sha256

from app.contracts import ChatFilters, ChatMessage, ChatSource, Chunk, Scope
from app.core.config import now, uid
from app.db.memory import require
from app.documents.parsers.chat import parse_chat


class Inbox:
    def __init__(self, repo):
        self.repo = repo
        self.sources = {}
        self.messages = {}
        self.batches = {}
        self.deleted = {}
        self.links = {}
        self.indices = {}

    def source(self, kb, source):
        self.repo.scope(kb)
        require(self.sources.get(source, {}).get("kb_id") == kb)
        return self.sources[source]

    def create(self, kb, name, kind, timezone):
        source_id = uid()
        row = dict(
            self.repo.scope(kb),
            source_id=source_id,
            name=name,
            kind=kind,
            timezone=timezone,
        )
        self.sources[source_id] = row
        return row

    def import_text(self, kb, source, text, *, pending=False):
        group = self.source(kb, source)
        text = (
            text.removeprefix("\ufeff")
            .replace("\r\n", "\n")
            .replace("\r", "\n")
            .strip("\n")
        )
        raw = text.encode()
        digest = sha256(raw).hexdigest()
        require(
            (source, digest) not in self.batches.values(),
            "DUPLICATE_DOCUMENT",
            "这个会话已导入相同内容",
        )
        rows = parse_chat(text)
        doc_id = uid()
        scope = self.repo.scope(kb)
        doc = dict(
            scope,
            doc_id=doc_id,
            filename=f"聊天记录 · {group['name']}.txt",
            size_bytes=len(raw),
            created_at=now(),
            updated_at=now(),
            status="pending",
            error_code=None,
            error_message=None,
        )
        offset = 0
        for row in rows:
            msg = uid()
            self.messages[msg] = dict(
                scope, **row, msg_id=msg, source_id=source, doc_id=doc_id
            )
            self.links[msg] = [
                dict(scope, doc_id=doc_id, msg_id=msg, position=0, chunk_id=uid())
                for _ in range(0, len(row["body"]), 500)
            ]
            for link in self.links[msg]:
                self.indices[link["chunk_id"]] = offset
                offset += 1
        self.batches[doc_id] = (source, digest)
        # 保留 v1 文档状态及删除入口。禁止把聊天当作普通文档交给全库问答。
        self.repo.docs[doc_id] = dict(doc, status="pending" if pending else "ready")
        self.repo.chunks[doc_id] = []
        return doc

    def rows(self, kb, source):
        self.source(kb, source)
        return sorted(
            (m for m in self.messages.values() if m["source_id"] == source),
            key=lambda m: (m["sent_at"], m["seq"]),
        )

    def select(self, scope: Scope, filters: ChatFilters) -> list[ChatMessage]:
        kb = scope["kb_id"]
        require(scope == self.repo.scope(kb))
        start = (
            datetime.fromisoformat(filters["start_at"])
            if "start_at" in filters
            else None
        )
        end = datetime.fromisoformat(filters["end_at"]) if "end_at" in filters else None
        require(not start or not end or start < end, "VALIDATION_ERROR", "时间范围无效")
        return [
            dict(row, sent_at=row["sent_at"].isoformat())
            for row in self.rows(kb, filters["source_id"])
            if self.repo.docs[row["doc_id"]]["status"] == "ready"
            and ("sender" not in filters or filters["sender"] == row["sender"])
            and (not start or row["sent_at"] >= start)
            and (not end or row["sent_at"] < end)
        ]

    def candidates(
        self, scope: Scope, filters: ChatFilters
    ) -> list[tuple[Chunk, ChatSource]]:
        return self._pairs(scope, self.select(scope, filters))

    def batch_chunks(self, key):
        """Only the indexing path can see an unfinished batch."""
        doc_id = key["doc_id"]
        require(key == self.repo.key(doc_id) and doc_id in self.batches)
        rows = [
            dict(row, sent_at=row["sent_at"].isoformat())
            for row in self.messages.values()
            if row["doc_id"] == doc_id
        ]
        return [c for c, _ in self._pairs(self.repo.scope(key["kb_id"]), rows)]

    def _pairs(self, scope, rows):
        result = []
        for row in rows:
            doc = row["doc_id"]
            name = self.sources[row["source_id"]]["name"]
            for index, link in enumerate(self.links[row["msg_id"]]):
                text = row["body"][index * 500 : (index + 1) * 500]
                chunk = dict(
                    scope,
                    doc_id=doc,
                    chunk_id=link["chunk_id"],
                    chunk_index=self.indices[link["chunk_id"]],
                    text=text,
                    source=name,
                    page=None,
                )
                cite = dict(
                    type="chat",
                    ref=len(result) + 1,
                    source_id=row["source_id"],
                    source=name,
                    msg_id=row["msg_id"],
                    doc_id=doc,
                    chunk_id=link["chunk_id"],
                    sender=row["sender"],
                    sent_at=row["sent_at"],
                    excerpt=text,
                )
                result.append((chunk, cite))
        return result

    def evidence(self, kb, ids, source=None, *, confirming=False):
        self.repo.scope(kb)
        rows = []
        for msg in ids:
            if confirming:
                require(
                    self.deleted.get(msg) != kb,
                    "EVIDENCE_EXPIRED",
                    "来源已删除，请重新选择消息",
                )
            row = self.messages.get(msg)
            require(
                row
                and row["kb_id"] == kb
                and self.repo.docs[row["doc_id"]]["status"] == "ready"
            )
            source = source or row["source_id"]
            require(row["source_id"] == source)
            rows.append(row)
        return sorted(rows, key=lambda m: (m["sent_at"], m["seq"]))

    def remove(self, doc_id):
        self.batches.pop(doc_id)
        for msg, row in self.messages.items():
            if row["doc_id"] == doc_id:
                self.deleted[msg] = row["kb_id"]
                for link in self.links.pop(msg):
                    del self.indices[link["chunk_id"]]
        self.messages = {
            k: v for k, v in self.messages.items() if v["doc_id"] != doc_id
        }
        self.repo.chunks.pop(doc_id, None)

    def clear(self, kb):
        self.deleted = {msg: k for msg, k in self.deleted.items() if k != kb}
        self.sources = {k: v for k, v in self.sources.items() if v["kb_id"] != kb}
