"""Portable SQLAlchemy Core metadata for the persistent application.

The production database is created only from the reviewed SQL migrations.
``persistent_metadata`` is used by the SQLite test adapter and to describe the
columns the application expects without ever creating tables in MySQL.
"""

from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)

metadata = MetaData()

metadata_obj = metadata

users = Table(
    "users",
    metadata,
    Column("user_id", String(36), primary_key=True),
    Column("username", String(50), nullable=False, unique=True),
    Column("password_hash", String(255), nullable=False),
    Column("created_at", DateTime(), nullable=False),
)

knowledge_bases = Table(
    "knowledge_bases",
    metadata,
    Column("kb_id", String(36), primary_key=True),
    Column("user_id", String(36), nullable=False),
    Column("name", String(100), nullable=False),
    Column("description", String(500), nullable=False),
    Column("status", String(32), nullable=False),
    Column("created_at", DateTime(), nullable=False),
    Column("updated_at", DateTime(), nullable=False),
    UniqueConstraint("user_id", "kb_id", name="uq_kb_scope"),
    UniqueConstraint("user_id", "name", name="uq_kb_name"),
    ForeignKeyConstraint(["user_id"], ["users.user_id"], name="fk_kb_user"),
)

Index("uq_users_username_nocase", func.lower(users.c.username), unique=True)

message_sources = Table(
    "message_sources",
    metadata,
    Column("source_id", String(36), primary_key=True),
    Column("user_id", String(36), nullable=False),
    Column("kb_id", String(36), nullable=False),
    Column("name", String(80), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("timezone", String(64), nullable=False),
    Column("created_at", DateTime(), nullable=False),
    UniqueConstraint("user_id", "kb_id", "source_id", name="uq_source_scope"),
    ForeignKeyConstraint(
        ["user_id", "kb_id"],
        ["knowledge_bases.user_id", "knowledge_bases.kb_id"],
        name="fk_source_kb",
    ),
)

documents = Table(
    "documents",
    metadata,
    Column("doc_id", String(36), primary_key=True),
    Column("user_id", String(36), nullable=False),
    Column("kb_id", String(36), nullable=False),
    Column("filename", String(255), nullable=False),
    Column("storage_key", String(255), nullable=False, unique=True),
    Column("sha256", String(64), nullable=False),
    Column("size_bytes", BigInteger(), nullable=False),
    Column("status", String(32), nullable=False),
    Column("error_code", String(64)),
    Column("error_message", String(500)),
    Column("created_at", DateTime(), nullable=False),
    Column("updated_at", DateTime(), nullable=False),
    Column("source_id", String(36)),
    Column("dedup_scope", String(36), nullable=False),
    UniqueConstraint("user_id", "kb_id", "doc_id", name="uq_doc_scope"),
    UniqueConstraint(
        "kb_id", "dedup_scope", "sha256", name="uq_document_content"
    ),
    UniqueConstraint(
        "user_id", "kb_id", "doc_id", "source_id", name="uq_batch"
    ),
    ForeignKeyConstraint(
        ["user_id", "kb_id", "source_id"],
        [
            "message_sources.user_id",
            "message_sources.kb_id",
            "message_sources.source_id",
        ],
        name="fk_document_source",
    ),
    ForeignKeyConstraint(
        ["user_id", "kb_id"],
        ["knowledge_bases.user_id", "knowledge_bases.kb_id"],
        name="fk_document_kb",
    ),
    Index("ix_doc_state", "user_id", "kb_id", "status"),
)

chunks = Table(
    "chunks",
    metadata,
    Column("chunk_id", String(36), primary_key=True),
    Column("user_id", String(36), nullable=False),
    Column("kb_id", String(36), nullable=False),
    Column("doc_id", String(36), nullable=False),
    Column("chunk_index", Integer(), nullable=False),
    Column("text", Text(), nullable=False),
    Column("page", Integer()),
    Column("created_at", DateTime(), nullable=False),
    UniqueConstraint("doc_id", "chunk_index", name="uq_chunk_order"),
    UniqueConstraint(
        "user_id", "kb_id", "doc_id", "chunk_id", name="uq_chunk_scope"
    ),
    ForeignKeyConstraint(
        ["user_id", "kb_id", "doc_id"],
        ["documents.user_id", "documents.kb_id", "documents.doc_id"],
        name="fk_chunk_document",
    ),
)

conversations = Table(
    "conversations",
    metadata,
    Column("conversation_id", String(36), primary_key=True),
    Column("user_id", String(36), nullable=False),
    Column("kb_id", String(36), nullable=False),
    Column("title", String(100), nullable=False),
    Column("created_at", DateTime(), nullable=False),
    Column("updated_at", DateTime(), nullable=False),
    UniqueConstraint(
        "user_id", "kb_id", "conversation_id", name="uq_conversation_scope"
    ),
    ForeignKeyConstraint(
        ["user_id", "kb_id"],
        ["knowledge_bases.user_id", "knowledge_bases.kb_id"],
        name="fk_conversation_kb",
    ),
)

messages = Table(
    "messages",
    metadata,
    Column("message_id", String(36), primary_key=True),
    Column("user_id", String(36), nullable=False),
    Column("kb_id", String(36), nullable=False),
    Column("conversation_id", String(36), nullable=False),
    Column("seq", Integer(), nullable=False),
    Column("role", String(16), nullable=False),
    Column("mode", String(16), nullable=False),
    Column("content", Text(), nullable=False),
    Column("sources", JSON(), nullable=False),
    Column("warnings", JSON(), nullable=False),
    Column("created_at", DateTime(), nullable=False),
    # An unfiltered turn is SQL NULL. The default JSON ``None`` binding stores
    # the JSON literal ``null``, which violates messages_chk_4 in MySQL.
    Column("filters", JSON(none_as_null=True)),
    UniqueConstraint("conversation_id", "seq", name="uq_message_sequence"),
    ForeignKeyConstraint(
        ["user_id", "kb_id", "conversation_id"],
        [
            "conversations.user_id",
            "conversations.kb_id",
            "conversations.conversation_id",
        ],
        name="fk_message_conversation",
    ),
)

reports = Table(
    "reports",
    metadata,
    Column("report_id", String(36), primary_key=True),
    Column("user_id", String(36), nullable=False),
    Column("kb_id", String(36), nullable=False),
    Column("source_id", String(36)),
    Column("start_at", DateTime()),
    Column("end_at", DateTime()),
    Column("topic", String(200), nullable=False),
    Column("mode", String(16), nullable=False),
    Column("markdown", Text(), nullable=False),
    Column("sources", JSON(), nullable=False),
    Column("warnings", JSON(), nullable=False),
    Column("created_at", DateTime(), nullable=False),
    ForeignKeyConstraint(
        ["user_id", "kb_id"],
        ["knowledge_bases.user_id", "knowledge_bases.kb_id"],
        name="fk_report_kb",
    ),
)

chat_messages = Table(
    "chat_messages",
    metadata,
    Column("msg_id", String(36), primary_key=True),
    Column("user_id", String(36), nullable=False),
    Column("kb_id", String(36), nullable=False),
    Column("source_id", String(36), nullable=False),
    Column("doc_id", String(36), nullable=False),
    Column("seq", Integer(), nullable=False),
    Column("sender", String(255), nullable=False),
    Column("sent_at", DateTime(), nullable=False),
    Column("body", Text(), nullable=False),
    UniqueConstraint("doc_id", "seq", name="uq_chat_sequence"),
    UniqueConstraint(
        "user_id", "kb_id", "doc_id", "msg_id", name="uq_chat_message_scope"
    ),
    Index("ix_chat_timeline", "source_id", "sent_at", "seq"),
    Index("ix_chat_author", "source_id", "sender", "sent_at"),
    ForeignKeyConstraint(
        ["user_id", "kb_id", "doc_id", "source_id"],
        [
            "documents.user_id",
            "documents.kb_id",
            "documents.doc_id",
            "documents.source_id",
        ],
        name="fk_chat_document",
    ),
)

chunk_messages = Table(
    "chunk_messages",
    metadata,
    Column("user_id", String(36), nullable=False),
    Column("kb_id", String(36), nullable=False),
    Column("doc_id", String(36), nullable=False),
    Column("chunk_id", String(36), nullable=False, primary_key=True),
    Column("msg_id", String(36), nullable=False),
    Column("position", Integer(), nullable=False, primary_key=True),
    UniqueConstraint("msg_id", "chunk_id", name="uq_chunk_message_reverse"),
    ForeignKeyConstraint(
        ["user_id", "kb_id", "doc_id", "chunk_id"],
        ["chunks.user_id", "chunks.kb_id", "chunks.doc_id", "chunks.chunk_id"],
        name="fk_link_chunk",
    ),
    ForeignKeyConstraint(
        ["user_id", "kb_id", "doc_id", "msg_id"],
        [
            "chat_messages.user_id",
            "chat_messages.kb_id",
            "chat_messages.doc_id",
            "chat_messages.msg_id",
        ],
        name="fk_link_message",
    ),
)

reminders = Table(
    "reminders",
    metadata,
    Column("reminder_id", String(36), primary_key=True),
    Column("user_id", String(36), nullable=False),
    Column("kb_id", String(36), nullable=False),
    Column("request_id", String(36), nullable=False),
    Column("request_hash", String(64), nullable=False),
    Column("title", String(200), nullable=False),
    Column("assignee", String(80), nullable=False),
    Column("location", String(200), nullable=False),
    Column("due_at", DateTime(), nullable=False),
    Column("remind_at", DateTime(), nullable=False),
    Column("status", String(16), nullable=False),
    Column("read_at", DateTime()),
    Column("evidence_ids", JSON(), nullable=False),
    Column("version", Integer(), nullable=False),
    Column("created_at", DateTime(), nullable=False),
    Column("updated_at", DateTime(), nullable=False),
    UniqueConstraint("user_id", "request_id", name="uq_reminder_request"),
    Index("ix_reminder_due", "user_id", "kb_id", "status", "remind_at"),
    Index("ix_reminder_deadline", "user_id", "kb_id", "status", "due_at"),
    ForeignKeyConstraint(
        ["user_id", "kb_id"],
        ["knowledge_bases.user_id", "knowledge_bases.kb_id"],
        name="fk_reminder_kb",
    ),
)
