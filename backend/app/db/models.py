"""SQLAlchemy mappings. Reflect only the selected v2 database, never create it on import."""

from sqlalchemy.ext.declarative import DeferredReflection
from sqlalchemy.orm import DeclarativeBase


class Base(DeferredReflection, DeclarativeBase):
    __abstract__ = True


class User(Base):
    __tablename__ = "users"


class KnowledgeBase(Base):
    __tablename__ = "knowledge_bases"


class Document(Base):
    __tablename__ = "documents"


class Chunk(Base):
    __tablename__ = "chunks"


class Conversation(Base):
    __tablename__ = "conversations"


class Message(Base):
    __tablename__ = "messages"


class Report(Base):
    __tablename__ = "reports"


class MessageSource(Base):
    __tablename__ = "message_sources"


class ChatMessage(Base):
    __tablename__ = "chat_messages"


class ChunkMessage(Base):
    __tablename__ = "chunk_messages"


class Reminder(Base):
    __tablename__ = "reminders"


def prepare_models(engine):
    """Once per application, after migration. Bind to a single schema."""
    Base.prepare(engine)
    for table, required in {
        Message: {"filters"},
        Document: {"source_id", "dedup_scope"},
        Reminder: {"request_hash", "version", "evidence_ids"},
        Report: {"source_id", "start_at", "end_at"},
    }.items():
        if not required.issubset(table.__table__.columns.keys()):
            raise RuntimeError(f"{table.__tablename__} requires schema v2")
