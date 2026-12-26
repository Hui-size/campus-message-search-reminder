"""SQL-backed workspace used by the persistent HTTP application."""

from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
from sqlalchemy import and_, case, delete, func, select, update
from sqlalchemy.exc import IntegrityError

from app.agent.reports import readable_report
from app.agent.workflow import AgentService
from app.contracts import ChatFilters, ContractError
from app.core.config import uid
from app.core.security import hash_password, verify_password
from app.db.database import Database, as_db_time, as_iso
from app.db.tables import (
    chat_messages,
    chunk_messages,
    chunks,
    conversations,
    documents,
    knowledge_bases,
    message_sources,
    messages,
    reminders,
    reports,
    users,
)
from app.documents.parsers.mock import parse
from app.documents.splitter import split
from app.rag.chat import bounds, question_scopes
from app.rag.qa import RagService
from app.services.chat_batch import build_chat_batch

LIMIT = 2 * 1024 * 1024
ATTACHMENT_LIMIT = 20 * 1024 * 1024


def require(value, code="NOT_FOUND", message="资源不存在或不可访问"):
    if not value:
        raise ContractError(code, message)


def _utc_now() -> datetime:
    value = datetime.now(UTC).replace(tzinfo=None)
    return value.replace(microsecond=(value.microsecond // 1000) * 1000)


def _clock_naive(value: datetime) -> datetime:
    require(value.tzinfo is not None, "VALIDATION_ERROR", "时间必须带时区")
    result = value.astimezone(UTC).replace(tzinfo=None)
    return result.replace(microsecond=(result.microsecond // 1000) * 1000)


def _boundary_naive(value: datetime) -> datetime:
    """Keep sub-millisecond filter boundaries exact even though storage is ms."""
    require(value.tzinfo is not None, "VALIDATION_ERROR", "时间必须带时区")
    return value.astimezone(UTC).replace(tzinfo=None)


def create_account(db: Database, username: str, password: str) -> dict:
    user_id = uid()
    created = _utc_now()
    password_hash = hash_password(password)
    try:
        with db.write() as connection:
            connection.execute(
                users.insert().values(
                    user_id=user_id,
                    username=username,
                    password_hash=password_hash,
                    created_at=created,
                )
            )
    except IntegrityError:
        raise ContractError("USERNAME_TAKEN", "用户名已存在") from None
    return dict(user_id=user_id, username=username, created_at=as_iso(created))


def authenticate(db: Database, username: str, password: str) -> dict:
    with db.read() as connection:
        row = connection.execute(
            select(users).where(func.lower(users.c.username) == username.casefold())
        ).mappings().first()
    require(
        row and verify_password(password, row["password_hash"]),
        "UNAUTHORIZED",
        "用户名或密码错误",
    )
    return dict(
        user_id=row["user_id"],
        username=row["username"],
        created_at=as_iso(row["created_at"]),
    )


def load_user(db: Database, user_id: str) -> dict | None:
    with db.read() as connection:
        row = connection.execute(
            select(users).where(users.c.user_id == user_id)
        ).mappings().first()
    if not row:
        return None
    return dict(
        user_id=row["user_id"],
        username=row["username"],
        created_at=as_iso(row["created_at"]),
    )


class PersistentWorkspace:
    """Authoritative state in SQL; external model/vector services stay injectable."""

    def __init__(
        self,
        db: Database,
        user: dict,
        *,
        rag_factory=RagService,
        busy: set[str] | None = None,
    ):
        self.db = db
        self.user = dict(user)
        self.busy = busy if busy is not None else set()
        self.rag = rag_factory(self, self)
        provider = self.rag.provider if db.settings.rag_mode == "real" else None
        self.agent = AgentService(self.rag, self, self, provider=provider)

    # ------------------------------------------------------------------ scope
    def _kb(self, connection, kb_id: str, *, lock=False) -> dict:
        statement = select(knowledge_bases).where(
            knowledge_bases.c.kb_id == kb_id,
            knowledge_bases.c.user_id == self.user["user_id"],
        )
        if lock:
            statement = statement.with_for_update()
        row = connection.execute(statement).mappings().first()
        require(row and row["status"] == "active")
        return dict(row)

    def scope(self, kb_id: str) -> dict:
        with self.db.read() as connection:
            self._kb(connection, kb_id)
        return dict(user_id=self.user["user_id"], kb_id=kb_id)

    def key(self, doc_id: str) -> dict:
        with self.db.read() as connection:
            row = self._document(connection, doc_id)
        return dict(user_id=row["user_id"], kb_id=row["kb_id"], doc_id=doc_id)

    def _document(self, connection, doc_id: str) -> dict:
        row = connection.execute(
            select(documents).where(
                documents.c.doc_id == doc_id,
                documents.c.user_id == self.user["user_id"],
            )
        ).mappings().first()
        require(row)
        return dict(row)

    def _source(self, connection, kb_id: str, source_id: str) -> dict:
        self._kb(connection, kb_id)
        row = connection.execute(
            select(message_sources).where(
                message_sources.c.source_id == source_id,
                message_sources.c.user_id == self.user["user_id"],
                message_sources.c.kb_id == kb_id,
            )
        ).mappings().first()
        require(row)
        return dict(row)

    # ------------------------------------------------------------- knowledge
    @staticmethod
    def _kb_view(row) -> dict:
        return dict(
            kb_id=row["kb_id"],
            user_id=row["user_id"],
            name=row["name"],
            description=row["description"],
            status=row["status"],
            created_at=as_iso(row["created_at"]),
            updated_at=as_iso(row["updated_at"]),
        )

    def list_kbs(self) -> list[dict]:
        with self.db.read() as connection:
            rows = (
                connection.execute(
                    select(knowledge_bases)
                    .where(knowledge_bases.c.user_id == self.user["user_id"])
                    .order_by(knowledge_bases.c.created_at.desc())
                )
                .mappings()
                .all()
            )
        return [self._kb_view(row) for row in rows]

    def get_kb(self, kb_id: str) -> dict:
        with self.db.read() as connection:
            return self._kb_view(self._kb(connection, kb_id))

    def create_kb(self, data: dict) -> dict:
        kb_id, created = uid(), _utc_now()
        name = data["name"].strip()
        try:
            with self.db.write() as connection:
                require(
                    not connection.execute(
                        select(knowledge_bases.c.kb_id).where(
                            knowledge_bases.c.user_id == self.user["user_id"],
                            func.lower(knowledge_bases.c.name) == name.casefold(),
                        )
                    ).first(),
                    "KB_NAME_TAKEN",
                    "知识库名称重复",
                )
                connection.execute(
                    knowledge_bases.insert().values(
                        kb_id=kb_id,
                        user_id=self.user["user_id"],
                        name=name,
                        description=data.get("description", ""),
                        status="active",
                        created_at=created,
                        updated_at=created,
                    )
                )
        except IntegrityError:
            raise ContractError("KB_NAME_TAKEN", "知识库名称重复") from None
        return self.get_kb(kb_id)

    def _ensure_available(self, connection, kb_id: str) -> None:
        self._kb(connection, kb_id)
        busy_doc = connection.execute(
            select(documents.c.doc_id)
            .where(
                documents.c.user_id == self.user["user_id"],
                documents.c.kb_id == kb_id,
                documents.c.status.in_(("pending", "parsing", "indexing")),
            )
            .limit(1)
        ).first()
        require(not busy_doc, "BUSY", "资料处理中，请稍后再试")
        require(
            not any(
                conversation_id in self.busy
                for conversation_id in connection.execute(
                    select(conversations.c.conversation_id).where(
                        conversations.c.user_id == self.user["user_id"],
                        conversations.c.kb_id == kb_id,
                    )
                ).scalars()
            ),
            "BUSY",
            "生成中，请稍后再试",
        )

    def delete_kb(self, kb_id: str) -> dict:
        with self.db.write() as connection:
            self._ensure_available(connection, kb_id)
            owned = dict(
                user_id=self.user["user_id"], kb_id=kb_id
            )
            if self.db.settings.rag_mode == "real":
                self.rag.delete_kb(owned)
            keys = connection.execute(
                select(documents.c.storage_key).where(
                    documents.c.user_id == owned["user_id"],
                    documents.c.kb_id == kb_id,
                    documents.c.source_id.is_(None),
                )
            ).scalars().all()
            for table in (
                messages,
                conversations,
                reports,
                reminders,
                chunk_messages,
                chunks,
                chat_messages,
                documents,
                message_sources,
            ):
                connection.execute(
                    delete(table).where(
                        table.c.user_id == owned["user_id"], table.c.kb_id == kb_id
                    )
                )
            connection.execute(
                delete(knowledge_bases).where(
                    knowledge_bases.c.user_id == owned["user_id"],
                    knowledge_bases.c.kb_id == kb_id,
                )
            )
        for key in keys:
            self._remove_stored(key)
        return {"deleted": True}

    # -------------------------------------------------------------- documents
    @staticmethod
    def _document_view(row) -> dict:
        return dict(
            user_id=row["user_id"],
            kb_id=row["kb_id"],
            doc_id=row["doc_id"],
            filename=row["filename"],
            size_bytes=row["size_bytes"],
            created_at=as_iso(row["created_at"]),
            updated_at=as_iso(row["updated_at"]),
            status=row["status"],
            error_code=row["error_code"],
            error_message=row["error_message"],
        )

    def list_documents(self, kb_id: str) -> list[dict]:
        with self.db.read() as connection:
            self._kb(connection, kb_id)
            rows = (
                connection.execute(
                    select(documents)
                    .where(
                        documents.c.user_id == self.user["user_id"],
                        documents.c.kb_id == kb_id,
                    )
                    .order_by(documents.c.created_at.desc())
                )
                .mappings()
                .all()
            )
        return [self._document_view(row) for row in rows]

    def get_document(self, doc_id: str) -> dict:
        with self.db.read() as connection:
            return self._document_view(self._document(connection, doc_id))

    def _attachment_path(self, storage_key: str) -> Path:
        target = (self.db.settings.storage_dir / storage_key).resolve()
        root = self.db.settings.storage_dir.resolve()
        require(target.is_relative_to(root), "VALIDATION_ERROR", "存储路径无效")
        return target

    def _write_stored(self, storage_key: str, data: bytes) -> None:
        target = self._attachment_path(storage_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + "." + secrets.token_hex(8) + ".tmp")
        try:
            with temporary.open("xb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            if temporary.exists():
                temporary.unlink()

    def _remove_stored(self, storage_key: str | None) -> None:
        if not storage_key:
            return
        try:
            target = self._attachment_path(storage_key)
        except ContractError:
            return
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass

    def upload(
        self, kb_id: str, filename: str, data: bytes, *, process: bool = True
    ) -> dict:
        require(
            Path(filename).suffix.lower() in (".md", ".pdf", ".txt"),
            "UNSUPPORTED_TYPE",
            "仅支持 PDF、MD、TXT",
        )
        require(data, "EMPTY_FILE", "文件为空")
        require(len(data) <= ATTACHMENT_LIMIT, "FILE_TOO_LARGE", "文件超过 20 MiB")
        scope = self.scope(kb_id)
        doc_id, created = uid(), _utc_now()
        storage_key = f"attachments/{uid()}.bin"
        digest = sha256(data).hexdigest()
        row = dict(
            scope,
            doc_id=doc_id,
            filename=filename,
            storage_key=storage_key,
            sha256=digest,
            size_bytes=len(data),
            status="pending",
            error_code=None,
            error_message=None,
            created_at=created,
            updated_at=created,
            source_id=None,
            dedup_scope="file",
        )
        self._write_stored(storage_key, data)
        try:
            with self.db.write() as connection:
                self._kb(connection, kb_id)
                connection.execute(documents.insert().values(**row))
        except IntegrityError:
            self._remove_stored(storage_key)
            raise ContractError("DUPLICATE_DOCUMENT", "此库已有相同内容") from None
        except BaseException:
            self._remove_stored(storage_key)
            raise
        pending = self._document_view(row)
        if process:
            self._process_attachment(doc_id)
        return pending

    def _key_from_row(self, row) -> dict:
        return dict(user_id=row["user_id"], kb_id=row["kb_id"], doc_id=row["doc_id"])

    def _set_failed(self, doc_id: str, exc: Exception) -> None:
        code = exc.code if isinstance(exc, ContractError) else "INDEX_UNAVAILABLE"
        message = (
            exc.message if isinstance(exc, ContractError) else "索引服务暂时不可用"
        )
        with self.db.write() as connection:
            connection.execute(
                update(documents)
                .where(
                    documents.c.doc_id == doc_id,
                    documents.c.user_id == self.user["user_id"],
                )
                .values(
                    status="failed",
                    error_code=code,
                    error_message=message[:500],
                    updated_at=_utc_now(),
                )
            )

    def _mark_ready(self, doc_id: str) -> None:
        with self.db.write() as connection:
            connection.execute(
                update(documents)
                .where(
                    documents.c.doc_id == doc_id,
                    documents.c.user_id == self.user["user_id"],
                    documents.c.status == "indexing",
                )
                .values(
                    status="ready",
                    error_code=None,
                    error_message=None,
                    updated_at=_utc_now(),
                )
            )

    def _call_index(self, doc_id: str) -> None:
        with self.db.read() as connection:
            row = self._document(connection, doc_id)
            chunks_for_doc = connection.execute(
                select(chunks)
                .where(chunks.c.doc_id == doc_id, chunks.c.user_id == row["user_id"])
                .order_by(chunks.c.chunk_index)
            ).mappings().all()
        key = self._key_from_row(row)
        payload = [
            dict(
                key,
                chunk_id=item["chunk_id"],
                chunk_index=item["chunk_index"],
                text=item["text"],
                source=row["filename"],
                page=item["page"],
            )
            for item in chunks_for_doc
        ]
        count = self.rag.index_documents(key, payload)
        require(count == len(payload), "INDEX_UNAVAILABLE", "分块写入数量不一致")

    def _process_attachment(self, doc_id: str) -> None:
        try:
            with self.db.read() as connection:
                row = self._document(connection, doc_id)
                existing = connection.execute(
                    select(chunks.c.chunk_id).where(
                        chunks.c.doc_id == doc_id, chunks.c.user_id == row["user_id"]
                    ).limit(1)
                ).first()
            # A retry after a partial vector write must reuse the original IDs.
            if existing:
                self._index_saved(doc_id)
                return
            data = self._attachment_path(row["storage_key"]).read_bytes()
            key = self._key_from_row(row)
            found = split(key, row["filename"], parse(row["filename"], data))
            with self.db.write() as connection:
                self._document(connection, doc_id)
                connection.execute(
                    delete(chunk_messages).where(
                        chunk_messages.c.user_id == self.user["user_id"],
                        chunk_messages.c.doc_id == doc_id,
                    )
                )
                connection.execute(
                    delete(chunks).where(
                        chunks.c.user_id == self.user["user_id"],
                        chunks.c.doc_id == doc_id,
                    )
                )
                if found:
                    connection.execute(
                        chunks.insert(),
                        [
                            dict(
                                user_id=key["user_id"],
                                kb_id=key["kb_id"],
                                doc_id=doc_id,
                                chunk_id=item["chunk_id"],
                                chunk_index=item["chunk_index"],
                                text=item["text"],
                                page=item["page"],
                                created_at=_utc_now(),
                            )
                            for item in found
                        ],
                    )
                connection.execute(
                    update(documents)
                    .where(documents.c.doc_id == doc_id)
                    .values(status="indexing", error_code=None, error_message=None)
                )
            self._call_index(doc_id)
            self._mark_ready(doc_id)
        except Exception as exc:
            self._set_failed(doc_id, exc)

    # --------------------------------------------------------------- sources
    def create_source(
        self, kb_id: str, name: str, kind: str, timezone: str
    ) -> dict:
        source_id, created = uid(), _utc_now()
        with self.db.write() as connection:
            self._kb(connection, kb_id)
            connection.execute(
                message_sources.insert().values(
                    source_id=source_id,
                    user_id=self.user["user_id"],
                    kb_id=kb_id,
                    name=name,
                    kind=kind,
                    timezone=timezone,
                    created_at=created,
                )
            )
        return dict(
            user_id=self.user["user_id"],
            kb_id=kb_id,
            source_id=source_id,
            name=name,
            kind=kind,
            timezone=timezone,
        )

    def list_sources(self, kb_id: str) -> list[dict]:
        with self.db.read() as connection:
            self._kb(connection, kb_id)
            rows = (
                connection.execute(
                    select(message_sources)
                    .where(
                        message_sources.c.user_id == self.user["user_id"],
                        message_sources.c.kb_id == kb_id,
                    )
                    .order_by(message_sources.c.created_at.desc())
                )
                .mappings()
                .all()
            )
            result = []
            for row in rows:
                doc_ids = connection.execute(
                    select(documents.c.doc_id)
                    .where(
                        documents.c.user_id == row["user_id"],
                        documents.c.kb_id == row["kb_id"],
                        documents.c.source_id == row["source_id"],
                    )
                    .order_by(documents.c.created_at)
                ).scalars().all()
                result.append(
                    dict(
                        user_id=row["user_id"],
                        kb_id=row["kb_id"],
                        source_id=row["source_id"],
                        name=row["name"],
                        kind=row["kind"],
                        timezone=row["timezone"],
                        doc_ids=doc_ids,
                    )
                )
        return result

    def _lock_source(self, connection, kb_id, source_id):
        # SQLite already uses BEGIN IMMEDIATE. On MySQL serialize with imports.
        self._kb(connection, kb_id, lock=True)
        group = self._source(connection, kb_id, source_id)
        scope = dict(user_id=self.user["user_id"], kb_id=kb_id, source_id=source_id)
        rows = connection.execute(
            select(documents.c.doc_id, documents.c.status)
            .filter_by(**scope).with_for_update()
        ).all()
        require(all(row.status in ("ready", "failed") for row in rows),
                "BUSY", "聊天记录处理中，请稍后再试")
        return group, scope, [row.doc_id for row in rows]

    def rename_source(self, kb_id, source_id, name):
        with self.db.write() as connection:
            group, scope, ids = self._lock_source(connection, kb_id, source_id)
            connection.execute(update(message_sources).filter_by(**scope).values(name=name))
            connection.execute(
                update(documents).filter_by(**scope)
                .values(filename=f"聊天记录 · {name}.txt", updated_at=_utc_now())
            )
            return dict(scope, name=name, kind=group["kind"], timezone=group["timezone"], doc_ids=ids)

    def purge_source(self, kb_id, source_id, drop):
        with self.db.write() as connection:
            _, scope, ids = self._lock_source(connection, kb_id, source_id)
            owner = dict(user_id=scope["user_id"], kb_id=kb_id)
            if ids:
                # Keep the SQL rows on index errors so the same operation can be retried.
                if self.db.settings.rag_mode == "real":
                    self.rag.delete_batches(owner, ids)
                else:
                    for doc_id in ids:
                        self.rag.delete_document(dict(owner, doc_id=doc_id))
                batches = select(documents.c.doc_id).filter_by(**scope)
                for table in (chunk_messages, chunks):
                    connection.execute(
                        delete(table).filter_by(**owner).where(table.c.doc_id.in_(batches))
                    )
                connection.execute(delete(chat_messages).filter_by(**scope))
                connection.execute(delete(documents).filter_by(**scope))
            if drop:
                connection.execute(delete(message_sources).filter_by(**scope))
        return {"deleted": True}

    # ------------------------------------------------------------------ chat
    def import_chat(
        self, kb_id: str, source_id: str, text: str, *, process: bool = True
    ) -> dict:
        normalized = (
            text.removeprefix("\ufeff")
            .replace("\r\n", "\n")
            .replace("\r", "\n")
            .strip("\n")
        )
        raw = normalized.encode("utf8")
        digest = sha256(raw).hexdigest()
        doc_id, created = uid(), _utc_now()
        with self.db.read() as connection:
            group = self._source(connection, kb_id, source_id)
        storage_key = f"chat/{doc_id}"
        doc = dict(
            user_id=self.user["user_id"],
            kb_id=kb_id,
            doc_id=doc_id,
            filename=f"聊天记录 · {group['name']}.txt",
            storage_key=storage_key,
            sha256=digest,
            size_bytes=len(raw),
            status="pending",
            error_code=None,
            error_message=None,
            created_at=created,
            updated_at=created,
            source_id=source_id,
            dedup_scope=source_id,
        )
        msg_rows, chunk_rows, link_rows = build_chat_batch(
            self._key_from_row(doc), source_id, group["name"], normalized
        )
        for row in msg_rows:
            row["sent_at"] = as_db_time(row["sent_at"])
        for chunk in chunk_rows:
            chunk["created_at"] = created
        try:
            with self.db.write() as connection:
                self._kb(connection, kb_id, lock=True)
                current = self._source(connection, kb_id, source_id)
                doc["filename"] = f"聊天记录 · {current['name']}.txt"
                connection.execute(documents.insert().values(**doc))
                connection.execute(chat_messages.insert(), msg_rows)
                if chunk_rows:
                    connection.execute(chunks.insert(), chunk_rows)
                    # Links reference both newly staged tables and remain invisible
                    # until the document status becomes ready.
                    connection.execute(chunk_messages.insert(), link_rows)
        except IntegrityError:
            raise ContractError(
                "DUPLICATE_DOCUMENT", "这个会话已导入相同内容"
            ) from None
        pending = self._document_view(doc)
        if process:
            self._index_chat(doc_id)
        return pending

    def _index_chat(self, doc_id: str) -> None:
        self._index_saved(doc_id, chat=True)

    def _index_saved(self, doc_id: str, *, chat=False) -> None:
        try:
            with self.db.write() as connection:
                row = self._document(connection, doc_id)
                require((row["source_id"] is not None) == chat, "DOCUMENT_FAILED", "批次类型不匹配")
                connection.execute(
                    update(documents)
                    .where(documents.c.doc_id == doc_id)
                    .values(
                        status="indexing",
                        error_code=None,
                        error_message=None,
                        updated_at=_utc_now(),
                    )
                )
            self._call_index(doc_id)
            self._mark_ready(doc_id)
        except Exception as exc:
            self._set_failed(doc_id, exc)

    def retry_plan(self, doc_id: str) -> tuple[dict, bool]:
        with self.db.write() as connection:
            row = self._document(connection, doc_id)
            result = connection.execute(
                update(documents)
                .where(documents.c.doc_id == doc_id, documents.c.status == "failed")
                .values(status="pending", error_code=None, error_message=None, updated_at=_utc_now())
            )
            require(result.rowcount == 1, "DOC_NOT_READY", "仅可重试失败文档")
        pending = dict(self._document_view(row), status="pending", error_code=None, error_message=None)
        return pending, row["source_id"] is not None

    def retry_document(self, doc_id: str) -> dict:
        pending, chat = self.retry_plan(doc_id)
        if chat:
            self._index_chat(doc_id)
        else:
            self._process_attachment(doc_id)
        return pending

    def delete_document(self, doc_id: str) -> dict:
        with self.db.read() as connection:
            row = self._document(connection, doc_id)
            self._ensure_available(connection, row["kb_id"])
        key = self._key_from_row(row)
        self.rag.delete_document(key)
        with self.db.write() as connection:
            row = self._document(connection, doc_id)
            owned = dict(user_id=self.user["user_id"], doc_id=doc_id)
            connection.execute(
                delete(chunk_messages).where(
                    chunk_messages.c.user_id == owned["user_id"],
                    chunk_messages.c.doc_id == doc_id,
                )
            )
            connection.execute(
                delete(chunks).where(
                    chunks.c.user_id == owned["user_id"], chunks.c.doc_id == doc_id
                )
            )
            connection.execute(
                delete(chat_messages).where(
                    chat_messages.c.user_id == owned["user_id"],
                    chat_messages.c.doc_id == doc_id,
                )
            )
            connection.execute(
                delete(documents).where(
                    documents.c.user_id == owned["user_id"],
                    documents.c.doc_id == doc_id,
                )
            )
        if row["source_id"] is None:
            self._remove_stored(row["storage_key"])
        return {"deleted": True}

    def select(self, scope: dict, filters: ChatFilters) -> list[dict]:
        require(scope == self.scope(scope["kb_id"]))
        start, end = bounds(filters)
        with self.db.read() as connection:
            self._source(connection, scope["kb_id"], filters["source_id"])
            conditions = [
                chat_messages.c.user_id == scope["user_id"],
                chat_messages.c.kb_id == scope["kb_id"],
                chat_messages.c.source_id == filters["source_id"],
                documents.c.status == "ready",
            ]
            if "sender" in filters:
                conditions.append(chat_messages.c.sender == filters["sender"])
            if start is not None:
                conditions.append(chat_messages.c.sent_at >= _boundary_naive(start))
            if end is not None:
                conditions.append(chat_messages.c.sent_at < _boundary_naive(end))
            rows = (
                connection.execute(
                    select(chat_messages)
                    .join(
                        documents,
                        and_(
                            documents.c.user_id == chat_messages.c.user_id,
                            documents.c.kb_id == chat_messages.c.kb_id,
                            documents.c.doc_id == chat_messages.c.doc_id,
                        ),
                    )
                    .where(*conditions)
                    .order_by(
                        chat_messages.c.sent_at,
                        chat_messages.c.seq,
                        chat_messages.c.doc_id,
                        chat_messages.c.msg_id,
                    )
                )
                .mappings()
                .all()
            )
        return [
            dict(
                user_id=row["user_id"],
                kb_id=row["kb_id"],
                doc_id=row["doc_id"],
                source_id=row["source_id"],
                msg_id=row["msg_id"],
                seq=row["seq"],
                sender=row["sender"],
                sent_at=as_iso(row["sent_at"]),
                body=row["body"],
            )
            for row in rows
        ]

    def candidates(self, scope: dict, filters: ChatFilters):
        require(scope == self.scope(scope["kb_id"]))
        start, end = bounds(filters)
        with self.db.read() as connection:
            group = self._source(connection, scope["kb_id"], filters["source_id"])
            conditions = [
                chat_messages.c.user_id == scope["user_id"],
                chat_messages.c.kb_id == scope["kb_id"],
                chat_messages.c.source_id == filters["source_id"],
                documents.c.status == "ready",
            ]
            if "sender" in filters:
                conditions.append(chat_messages.c.sender == filters["sender"])
            if start is not None:
                conditions.append(chat_messages.c.sent_at >= _boundary_naive(start))
            if end is not None:
                conditions.append(chat_messages.c.sent_at < _boundary_naive(end))
            # Check the unfiltered mapping, even if only one sender is selected.
            # Position 1 exists only in a shared block. Single-message blocks
            # already contain the exact excerpt (including legacy long parts).
            sibling = chunk_messages.alias()
            shared = select(1).where(
                sibling.c.chunk_id == chunks.c.chunk_id,
                sibling.c.position == 1,
            ).exists()
            excerpt = case((shared, chat_messages.c.body), else_=chunks.c.text)
            rows = (
                connection.execute(
                    select(
                        chunks.c.chunk_id,
                        chunks.c.chunk_index,
                        excerpt.label("excerpt"),
                        chunks.c.page,
                        chat_messages.c.msg_id,
                        chat_messages.c.doc_id,
                        chat_messages.c.seq,
                        chat_messages.c.sender,
                        chat_messages.c.sent_at,
                    )
                    .select_from(
                        chunk_messages.join(
                            chunks,
                            and_(
                                chunks.c.user_id == chunk_messages.c.user_id,
                                chunks.c.kb_id == chunk_messages.c.kb_id,
                                chunks.c.doc_id == chunk_messages.c.doc_id,
                                chunks.c.chunk_id == chunk_messages.c.chunk_id,
                            ),
                        )
                        .join(
                            chat_messages,
                            and_(
                                chat_messages.c.user_id == chunk_messages.c.user_id,
                                chat_messages.c.kb_id == chunk_messages.c.kb_id,
                                chat_messages.c.doc_id == chunk_messages.c.doc_id,
                                chat_messages.c.msg_id == chunk_messages.c.msg_id,
                            ),
                        )
                        .join(
                            documents,
                            and_(
                                documents.c.user_id == chat_messages.c.user_id,
                                documents.c.kb_id == chat_messages.c.kb_id,
                                documents.c.doc_id == chat_messages.c.doc_id,
                            ),
                        )
                    )
                    .where(*conditions)
                    .order_by(
                        chat_messages.c.sent_at,
                        chat_messages.c.seq,
                        chunks.c.chunk_index,
                        chunk_messages.c.position,
                    )
                )
                .mappings()
                .all()
            )
        pairs = []
        for index, row in enumerate(rows, 1):
            chunk = dict(
                user_id=scope["user_id"],
                kb_id=scope["kb_id"],
                doc_id=row["doc_id"],
                chunk_id=row["chunk_id"],
                chunk_index=row["chunk_index"],
                text=row["excerpt"],
                source=group["name"],
                page=row["page"],
            )
            cite = dict(
                type="chat",
                ref=index,
                source_id=filters["source_id"],
                source=group["name"],
                msg_id=row["msg_id"],
                doc_id=row["doc_id"],
                chunk_id=row["chunk_id"],
                sender=row["sender"],
                sent_at=as_iso(row["sent_at"]),
                excerpt=row["excerpt"],
            )
            pairs.append((chunk, cite))
        return pairs

    def evidence(
        self, kb_id: str, ids: list[str], source: str | None = None, *, confirming=False
    ) -> list[dict]:
        scope = self.scope(kb_id)
        with self.db.read() as connection:
            rows = (
                connection.execute(
                    select(chat_messages)
                    .join(
                        documents,
                        and_(
                            documents.c.user_id == chat_messages.c.user_id,
                            documents.c.kb_id == chat_messages.c.kb_id,
                            documents.c.doc_id == chat_messages.c.doc_id,
                        ),
                    )
                    .where(
                        chat_messages.c.user_id == scope["user_id"],
                        chat_messages.c.kb_id == kb_id,
                        chat_messages.c.msg_id.in_(ids),
                        documents.c.status == "ready",
                    )
                )
                .mappings()
                .all()
            )
        found = {row["msg_id"]: dict(row) for row in rows}
        if any(msg_id not in found for msg_id in ids):
            if confirming:
                raise ContractError(
                    "EVIDENCE_EXPIRED", "来源已删除或不可用，请重新选择消息"
                )
            raise ContractError("NOT_FOUND", "资源不存在或不可访问")
        selected_source = source or found[ids[0]]["source_id"]
        if any(found[msg_id]["source_id"] != selected_source for msg_id in ids):
            raise ContractError("NOT_FOUND", "资源不存在或不可访问")
        result = []
        for msg_id in dict.fromkeys(ids):
            row = found[msg_id]
            result.append(
                dict(
                    user_id=row["user_id"],
                    kb_id=row["kb_id"],
                    doc_id=row["doc_id"],
                    source_id=row["source_id"],
                    msg_id=msg_id,
                    seq=row["seq"],
                    sender=row["sender"],
                    sent_at=as_iso(row["sent_at"]),
                    body=row["body"],
                    _sort=(row["sent_at"], row["seq"]),
                )
            )
        return sorted(result, key=lambda row: row["_sort"])

    async def extract_tasks(self, data: dict):
        rows = self.evidence(data["kb_id"], data["msg_ids"], data["source_id"])
        for row in rows:
            row.pop("_sort", None)
        return await self.agent.extract(rows)

    # -------------------------------------------------------------- reminders
    @staticmethod
    def _reminder_hash(values: dict) -> str:
        canonical = {
            "assignee": values["assignee"],
            "due_at": as_iso(values["due_at"]),
            "evidence_ids": values["evidence_ids"],
            "location": values["location"],
            "remind_at": as_iso(values["remind_at"]),
            "title": values["title"],
        }
        raw = json.dumps(
            canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf8")
        return sha256(raw).hexdigest()

    @staticmethod
    def _validate_reminder_times(values: dict, clock: datetime, confirmed: bool):
        require(
            values["remind_at"] <= values["due_at"],
            "VALIDATION_ERROR",
            "提醒不能晚于截止时间",
        )
        require(
            confirmed or values["due_at"] >= clock,
            "VALIDATION_ERROR",
            "截止时间已过，请再次确认",
        )

    def _present_reminder(self, connection, row, clock: datetime) -> dict:
        evidence_ids = list(row["evidence_ids"])
        present = set(
            connection.execute(
                select(chat_messages.c.msg_id).where(
                    chat_messages.c.user_id == row["user_id"],
                    chat_messages.c.kb_id == row["kb_id"],
                    chat_messages.c.msg_id.in_(evidence_ids),
                )
            ).scalars()
        ) if evidence_ids else set()
        active = row["status"] == "pending"
        return dict(
            kb_id=row["kb_id"],
            request_id=row["request_id"],
            reminder_id=row["reminder_id"],
            title=row["title"],
            assignee=row["assignee"],
            location=row["location"],
            due_at=as_iso(row["due_at"]),
            remind_at=as_iso(row["remind_at"]),
            evidence_ids=evidence_ids,
            status=row["status"],
            version=row["version"],
            read_at=as_iso(row["read_at"]),
            is_due=active and clock >= row["remind_at"],
            overdue=active and clock > row["due_at"],
            source_missing=any(msg_id not in present for msg_id in evidence_ids),
        )

    def _existing_request(
        self, connection, request_id: str, digest: str, clock: datetime
    ) -> dict:
        row = connection.execute(
            select(reminders).where(
                reminders.c.user_id == self.user["user_id"],
                reminders.c.request_id == request_id,
            )
        ).mappings().first()
        require(row)
        require(
            row["request_hash"] == digest, "REQUEST_CONFLICT", "确认编号已使用"
        )
        return self._present_reminder(connection, row, clock)

    def create_reminder(self, data: dict, clock: datetime) -> tuple[dict, bool]:
        values = dict(data)
        confirmed = bool(values.pop("confirm_past", False))
        values.setdefault("assignee", "")
        values.setdefault("location", "")
        for field in ("due_at", "remind_at"):
            values[field] = _clock_naive(datetime.fromisoformat(values[field]))
        current = _clock_naive(clock)
        digest = self._reminder_hash(values)
        self.scope(values["kb_id"])
        with self.db.read() as connection:
            existing = connection.execute(
                select(reminders.c.reminder_id).where(
                    reminders.c.user_id == self.user["user_id"],
                    reminders.c.request_id == values["request_id"],
                )
            ).first()
            if existing:
                return (
                    self._existing_request(
                        connection, values["request_id"], digest, current
                    ),
                    False,
                )
        self.evidence(
            values["kb_id"], values["evidence_ids"], confirming=True
        )
        self._validate_reminder_times(values, current, confirmed)
        reminder_id, created = uid(), _utc_now()
        row = dict(
            reminder_id=reminder_id,
            user_id=self.user["user_id"],
            kb_id=values["kb_id"],
            request_id=values["request_id"],
            request_hash=digest,
            title=values["title"],
            assignee=values["assignee"],
            location=values["location"],
            due_at=values["due_at"],
            remind_at=values["remind_at"],
            status="pending",
            read_at=None,
            evidence_ids=values["evidence_ids"],
            version=1,
            created_at=created,
            updated_at=created,
        )
        try:
            with self.db.write() as connection:
                # Recheck under the write transaction. This also makes a replay
                # deterministic on SQLite after waiting for BEGIN IMMEDIATE.
                existing = connection.execute(
                    select(reminders.c.reminder_id).where(
                        reminders.c.user_id == self.user["user_id"],
                        reminders.c.request_id == values["request_id"],
                    )
                ).first()
                if existing:
                    return (
                        self._existing_request(
                            connection, values["request_id"], digest, current
                        ),
                        False,
                    )
                connection.execute(reminders.insert().values(**row))
        except IntegrityError:
            with self.db.read() as connection:
                return (
                    self._existing_request(
                        connection, values["request_id"], digest, current
                    ),
                    False,
                )
        with self.db.read() as connection:
            return self._present_reminder(connection, row, current), True

    def list_reminders(
        self,
        kb_id: str,
        clock: datetime,
        *,
        view: str | None = None,
        status: str | None = None,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
    ) -> list[dict]:
        current = _clock_naive(clock)
        with self.db.read() as connection:
            self._kb(connection, kb_id)
            query = select(reminders).where(
                reminders.c.user_id == self.user["user_id"],
                reminders.c.kb_id == kb_id,
            )
            if status:
                query = query.where(reminders.c.status == status)
            rows = connection.execute(query).mappings().all()
            result = [self._present_reminder(connection, row, current) for row in rows]
        start = _boundary_naive(start_at) if start_at else None
        end = _boundary_naive(end_at) if end_at else None
        result = [
            item
            for item in result
            if (not view or item["is_due"])
            and (not status or item["status"] == status)
            and (
                not start
                or datetime.fromisoformat(item["due_at"].replace("Z", "+00:00"))
                >= start.replace(tzinfo=UTC)
            )
            and (
                not end
                or datetime.fromisoformat(item["due_at"].replace("Z", "+00:00"))
                < end.replace(tzinfo=UTC)
            )
        ]
        return sorted(result, key=lambda item: item["due_at"])

    def delete_completed(self, kb_id: str, reminder_ids: list[str]) -> dict:
        # Roll back the entire selection if any row changed or is outside the scope.
        with self.db.write() as connection:
            for start in range(0, len(reminder_ids), 500):
                ids = reminder_ids[start:start + 500]
                scope = (
                    reminders.c.user_id == self.user["user_id"],
                    reminders.c.kb_id == kb_id,
                    reminders.c.reminder_id.in_(ids),
                )
                states = connection.execute(
                    select(reminders.c.status).where(*scope).with_for_update()
                ).scalars().all()
                require(len(states) == len(ids))
                require(all(s == "completed" for s in states),
                        "STATUS_CONFLICT", "只能删除已完成的待办")
                result = connection.execute(
                    delete(reminders).where(*scope, reminders.c.status == "completed")
                )
                require(result.rowcount == len(ids), "STATUS_CONFLICT", "请刷新后重试")
        return {"deleted": True}

    def update_reminder(
        self, reminder_id: str, patch: dict, clock: datetime
    ) -> dict:
        changes = dict(patch)
        expected = changes.pop("version")
        confirmed = bool(changes.pop("confirm_past", False))
        mark_read = bool(changes.pop("read", False))
        for field in ("due_at", "remind_at"):
            if field in changes:
                changes[field] = _clock_naive(datetime.fromisoformat(changes[field]))
        current = _clock_naive(clock)
        with self.db.write() as connection:
            row = connection.execute(
                select(reminders)
                .where(
                    reminders.c.reminder_id == reminder_id,
                    reminders.c.user_id == self.user["user_id"],
                )
                .with_for_update()
            ).mappings().first()
            require(row)
            require(
                expected == row["version"], "VERSION_CONFLICT", "待办已更新，请刷新"
            )
            require(row["status"] == "pending", "STATUS_CONFLICT", "该待办已结束")
            require(mark_read or changes, "VALIDATION_ERROR", "缺少修改字段")
            time_changed = any(
                changed in changes and changes[changed] != row[changed]
                for changed in ("due_at", "remind_at")
            )
            values = dict(changes)
            if time_changed:
                final_times = dict(
                    due_at=values.get("due_at", row["due_at"]),
                    remind_at=values.get("remind_at", row["remind_at"]),
                )
                self._validate_reminder_times(final_times, current, confirmed)
                values["read_at"] = None
            elif mark_read:
                require(current >= row["remind_at"], "VALIDATION_ERROR", "尚未到提醒时间")
                values["read_at"] = current
            values.update(
                version=row["version"] + 1,
                updated_at=_utc_now(),
                status=values.get("status", row["status"]),
            )
            result = connection.execute(
                update(reminders)
                .where(
                    reminders.c.reminder_id == reminder_id,
                    reminders.c.user_id == self.user["user_id"],
                    reminders.c.version == expected,
                )
                .values(**values)
            )
            require(
                result.rowcount == 1, "VERSION_CONFLICT", "待办已更新，请刷新"
            )
            updated = dict(row)
            updated.update(values)
            return self._present_reminder(connection, updated, current)

    # --------------------------------------------------------- attachments/RAG
    def ready_chunks(self, scope: dict) -> list[dict]:
        with self.db.read() as connection:
            self._kb(connection, scope["kb_id"])
            rows = (
                connection.execute(
                    select(
                        chunks.c.chunk_id,
                        chunks.c.chunk_index,
                        chunks.c.text,
                        chunks.c.page,
                        documents.c.doc_id,
                        documents.c.filename,
                    )
                    .select_from(
                        chunks.join(
                            documents,
                            and_(
                                documents.c.user_id == chunks.c.user_id,
                                documents.c.kb_id == chunks.c.kb_id,
                                documents.c.doc_id == chunks.c.doc_id,
                            ),
                        )
                    )
                    .where(
                        chunks.c.user_id == self.user["user_id"],
                        chunks.c.kb_id == scope["kb_id"],
                        documents.c.status == "ready",
                        documents.c.source_id.is_(None),
                    )
                )
                .mappings()
                .all()
            )
        return [
            dict(
                user_id=self.user["user_id"],
                kb_id=scope["kb_id"],
                doc_id=row["doc_id"],
                chunk_id=row["chunk_id"],
                chunk_index=row["chunk_index"],
                text=row["text"],
                source=row["filename"],
                page=row["page"],
            )
            for row in rows
        ]

    def read_document(self, key: dict) -> list[dict]:
        with self.db.read() as connection:
            row = self._document(connection, key["doc_id"])
            require(
                row["user_id"] == key["user_id"]
                and row["kb_id"] == key["kb_id"]
                and row["source_id"] is None
                and row["status"] == "ready",
                "DOC_NOT_READY",
                "文档不可用",
            )
        return parse(row["filename"], self._attachment_path(row["storage_key"]).read_bytes())

    # --------------------------------------------------------------- AI chats
    def create_conversation(self, kb_id: str, title: str) -> dict:
        conversation_id, created = uid(), _utc_now()
        with self.db.write() as connection:
            self._kb(connection, kb_id)
            connection.execute(
                conversations.insert().values(
                    conversation_id=conversation_id,
                    user_id=self.user["user_id"],
                    kb_id=kb_id,
                    title=title,
                    created_at=created,
                    updated_at=created,
                )
            )
        return dict(
            user_id=self.user["user_id"],
            kb_id=kb_id,
            conversation_id=conversation_id,
            title=title,
            created_at=as_iso(created),
            updated_at=as_iso(created),
        )

    def list_conversations(self, kb_id: str) -> list[dict]:
        with self.db.read() as connection:
            self._kb(connection, kb_id)
            rows = (
                connection.execute(
                    select(conversations)
                    .where(
                        conversations.c.user_id == self.user["user_id"],
                        conversations.c.kb_id == kb_id,
                    )
                    .order_by(conversations.c.updated_at.desc())
                )
                .mappings()
                .all()
            )
        return [
            dict(
                user_id=row["user_id"],
                kb_id=row["kb_id"],
                conversation_id=row["conversation_id"],
                title=row["title"],
                created_at=as_iso(row["created_at"]),
                updated_at=as_iso(row["updated_at"]),
            )
            for row in rows
        ]

    def conversation(self, connection, conversation_id: str, *, lock=False) -> dict:
        query = select(conversations).where(
            conversations.c.conversation_id == conversation_id,
            conversations.c.user_id == self.user["user_id"],
        )
        if lock:
            query = query.with_for_update()
        row = connection.execute(query).mappings().first()
        require(row)
        return dict(row)

    @staticmethod
    def _message_view(row, *, visible=True) -> dict:
        return dict(
            conversation_id=row["conversation_id"],
            message_id=row["message_id"],
            seq=row["seq"],
            role=row["role"],
            mode=row["mode"],
            content=row["content"],
            sources=list(row["sources"] or []),
            warnings=list(row["warnings"] or []),
            created_at=as_iso(row["created_at"]),
        )

    def list_messages(self, connection, conversation_id: str) -> list[dict]:
        self.conversation(connection, conversation_id)
        return [
            dict(row)
            for row in connection.execute(
                select(messages)
                .where(
                    messages.c.conversation_id == conversation_id,
                    messages.c.user_id == self.user["user_id"],
                )
                .order_by(messages.c.seq)
            )
            .mappings()
            .all()
        ]

    def _sources_missing(self, connection, kb_id: str, sources: list[dict]) -> bool:
        chat_ids = [s["msg_id"] for s in sources if s.get("type") == "chat"]
        doc_ids = [s["doc_id"] for s in sources if s.get("type") == "local"]
        if chat_ids:
            found = set(
                connection.execute(
                    select(chat_messages.c.msg_id).where(
                        chat_messages.c.user_id == self.user["user_id"],
                        chat_messages.c.kb_id == kb_id,
                        chat_messages.c.msg_id.in_(chat_ids),
                    )
                ).scalars()
            )
            if any(item not in found for item in chat_ids):
                return True
        if doc_ids:
            found = set(
                connection.execute(
                    select(documents.c.doc_id).where(
                        documents.c.user_id == self.user["user_id"],
                        documents.c.kb_id == kb_id,
                        documents.c.doc_id.in_(doc_ids),
                        documents.c.status == "ready",
                    )
                ).scalars()
            )
            if any(item not in found for item in doc_ids):
                return True
        return False

    def delete_conversation(self, conversation_id: str) -> dict:
        with self.db.write() as connection:
            self.conversation(connection, conversation_id, lock=True)
            require(conversation_id not in self.busy, "BUSY", "会话生成中")
            for table in (messages, conversations):
                connection.execute(delete(table).where(
                    table.c.user_id == self.user["user_id"],
                    table.c.conversation_id == conversation_id,
                ))
        return {"deleted": True}

    def history(self, conversation_id: str) -> list[dict]:
        with self.db.read() as connection:
            rows = self.list_messages(connection, conversation_id)
            result = []
            for row in rows:
                view = self._message_view(row)
                if self._sources_missing(connection, row["kb_id"], view["sources"]):
                    view.update(
                        content="聊天来源已删除，请重新检索。",
                        sources=[],
                        warnings=["SOURCE_DELETED"],
                    )
                result.append(view)
        return result

    def sources_missing(self, kb_id: str, sources: list[dict]) -> bool:
        with self.db.read() as connection:
            return self._sources_missing(connection, kb_id, sources)

    def begin_generation(
        self, kb_id: str, conversation_id: str, mode: str, filters: dict | None
    ) -> tuple[dict, list[dict], dict[str, str]]:
        scope = self.scope(kb_id)
        if filters is not None:
            require(mode == "local", "VALIDATION_ERROR", "筛选问答仅支持本地模式")
            require(bool(filters.get("source_id")), "VALIDATION_ERROR", "筛选必须指定会话")
        parts = question_scopes(filters)
        with self.db.read() as connection:
            require(self.conversation(connection, conversation_id)["kb_id"] == kb_id)
            history = self.list_messages(connection, conversation_id)
        allowed = {
            row["msg_id"]: row["sender"] for part in parts for row in self.select(scope, part)
        }
        return scope, history, allowed

    def save_turn(
        self,
        kb_id: str,
        conversation_id: str,
        question: str,
        answer: str,
        evidence: dict,
        mode: str,
        filters: dict | None,
        expected_count: int,
    ) -> dict:
        created = _utc_now()
        pair_ids = [uid(), uid()]
        with self.db.write() as connection:
            require(self.conversation(connection, conversation_id, lock=True)["kb_id"] == kb_id)
            maximum = connection.execute(
                select(func.max(messages.c.seq)).where(
                    messages.c.conversation_id == conversation_id
                )
            ).scalar()
            require(
                (maximum or 0) == expected_count,
                "CONVERSATION_CONFLICT",
                "会话已有新消息，请重试",
            )
            rows = [
                dict(
                    message_id=pair_ids[0],
                    user_id=self.user["user_id"],
                    kb_id=kb_id,
                    conversation_id=conversation_id,
                    seq=expected_count + 1,
                    role="user",
                    mode=mode,
                    content=question,
                    sources=[],
                    warnings=[],
                    created_at=created,
                    filters=filters,
                ),
                dict(
                    message_id=pair_ids[1],
                    user_id=self.user["user_id"],
                    kb_id=kb_id,
                    conversation_id=conversation_id,
                    seq=expected_count + 2,
                    role="assistant",
                    mode=mode,
                    content=answer,
                    sources=evidence["sources"],
                    warnings=evidence["warnings"],
                    created_at=created,
                    filters=filters,
                ),
            ]
            connection.execute(messages.insert(), rows)
            connection.execute(
                update(conversations)
                .where(conversations.c.conversation_id == conversation_id)
                .values(updated_at=created)
            )
        return self._message_view(rows[1])

    # --------------------------------------------------------------- reports
    def analyze_chat(self, kb_id: str, filters: dict) -> dict:
        scope = self.scope(kb_id)
        return_value = self.agent  # keeps service composition explicit
        return return_value.analyze_chat(scope, filters)

    async def analyze_chat_async(self, kb_id: str, filters: dict) -> dict:
        return await self.agent.analyze_chat(self.scope(kb_id), filters)

    async def analyze_document_async(self, kb_id: str, doc_id: str) -> dict:
        key = self.key(doc_id)
        require(key["kb_id"] == kb_id)
        with self.db.read() as connection:
            row = self._document(connection, doc_id)
            require(row["source_id"] is None, "DOC_NOT_READY", "聊天摘要请输入来源")
        return await self.agent.analyze(key)

    async def build_report(self, data: dict) -> dict:
        scope = self.scope(data["kb_id"])
        filters = {
            key: data[key]
            for key in ("source_id", "start_at", "end_at")
            if key in data
        } or None
        draft = await self.agent.build_report(
            scope, data["topic"], data["mode"], filters=filters
        )
        report_id, created = uid(), _utc_now()
        start = _clock_naive(datetime.fromisoformat(data["start_at"])) if data.get("start_at") else None
        end = _clock_naive(datetime.fromisoformat(data["end_at"])) if data.get("end_at") else None
        row = dict(
            report_id=report_id,
            user_id=self.user["user_id"],
            kb_id=data["kb_id"],
            source_id=data.get("source_id"),
            start_at=start,
            end_at=end,
            topic=data["topic"],
            mode=data["mode"],
            markdown=draft["markdown"],
            sources=draft["sources"],
            warnings=draft["warnings"],
            created_at=created,
        )
        with self.db.write() as connection:
            self._kb(connection, data["kb_id"])
            if row["source_id"]:
                self._source(connection, data["kb_id"], row["source_id"])
            connection.execute(reports.insert().values(**row))
        return self._report_view(row)

    @staticmethod
    def _report_view(row) -> dict:
        result = dict(
            report_id=row["report_id"],
            kb_id=row["kb_id"],
            topic=row["topic"],
            mode=row["mode"],
            markdown=row["markdown"],
            sources=list(row["sources"] or []),
            warnings=list(row["warnings"] or []),
            created_at=as_iso(row["created_at"]),
        )
        for key in ("source_id", "start_at", "end_at"):
            if row[key] is not None:
                result[key] = as_iso(row[key]) if key != "source_id" else row[key]
        return result

    def _visible_report(self, connection, row) -> dict:
        view = self._report_view(row)
        if self._sources_missing(connection, row["kb_id"], view["sources"]):
            view.update(
                markdown="聊天来源已删除，请重新检索。",
                sources=[],
                warnings=["SOURCE_DELETED"],
            )
        return readable_report(view)

    def list_reports(self, kb_id: str) -> list[dict]:
        with self.db.read() as connection:
            self._kb(connection, kb_id)
            rows = (
                connection.execute(
                    select(reports)
                    .where(
                        reports.c.user_id == self.user["user_id"],
                        reports.c.kb_id == kb_id,
                    )
                    .order_by(reports.c.created_at.desc())
                )
                .mappings()
                .all()
            )
            return [self._visible_report(connection, row) for row in rows]

    def get_report(self, report_id: str) -> dict:
        with self.db.read() as connection:
            row = connection.execute(
                select(reports).where(
                    reports.c.report_id == report_id,
                    reports.c.user_id == self.user["user_id"],
                )
            ).mappings().first()
            require(row)
            return self._visible_report(connection, row)

    def download_report(self, report_id: str) -> bytes:
        return self.agent.export_markdown(self.get_report(report_id)["markdown"])
