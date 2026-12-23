"""纯函数：聊天分组、分块与消息映射。

本模块不做任何 I/O、不生成 chunk_id、不检查登录态或资源归属。
调用方必须先完成鉴权，并把同一用户、同一知识库、同一来源、同一批次
（doc_id）的消息传进来；这里只复制并校验 scope，不写死任何权限规则。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from hashlib import sha256
from typing import Any

from app.contracts import ContractError

DEFAULT_MAX_CHARS = 500
DEFAULT_MAX_MESSAGES = 8
DEFAULT_GAP_SECONDS = 30 * 60
DEFAULT_SEPARATOR = "\n"


@dataclass(frozen=True)
class ChatChunkConfig:
    """分块参数。上线前由后端与 RAG 负责人共同确认具体取值。"""

    max_chars: int = DEFAULT_MAX_CHARS
    max_messages: int = DEFAULT_MAX_MESSAGES
    gap_seconds: int | None = DEFAULT_GAP_SECONDS
    separator: str = DEFAULT_SEPARATOR

    def __post_init__(self) -> None:
        if self.max_chars < 1:
            raise ValueError("max_chars 必须大于 0")
        if self.max_messages < 1:
            raise ValueError("max_messages 必须大于 0")
        if self.gap_seconds is not None and self.gap_seconds < 0:
            raise ValueError("gap_seconds 不能为负数")
        if not self.separator:
            raise ValueError("separator 不能为空")


@dataclass(frozen=True)
class ChatChunkMessage:
    """一个块里的一条消息（或长消息的一段）及其原文/块内位置。"""

    msg_id: str
    sender: str
    sent_at: datetime
    position: int
    excerpt: str
    body_start: int
    body_end: int
    chunk_start: int
    chunk_end: int
    part_index: int
    is_partial: bool


@dataclass(frozen=True)
class ChatChunkPlan:
    """待由服务层落库的块。chunk_id 由服务层分配，本对象不持有。"""

    user_id: str
    kb_id: str
    doc_id: str
    source_id: str
    source: str
    chunk_index: int
    text: str
    messages: tuple[ChatChunkMessage, ...]

    @property
    def chunk_key(self) -> str:
        """稳定键，仅用于服务层重试时复用 ID，不是对外 chunk_id。"""

        links = ",".join(
            f"{item.msg_id}:{item.body_start}:{item.body_end}"
            for item in self.messages
        )
        payload = "\x1f".join(
            (
                self.user_id,
                self.kb_id,
                self.doc_id,
                self.source_id,
                str(self.chunk_index),
                self.text,
                links,
            )
        )
        return sha256(payload.encode("utf8")).hexdigest()


def excerpts_for_sender(chunk: ChatChunkPlan, sender: str) -> list[str]:
    """只返回该发送人在本块中的摘录，绝不拼接其他发送人的正文。"""

    return [item.excerpt for item in chunk.messages if item.sender == sender]


def plan_chat_chunks(
    messages: Sequence[Mapping[str, Any]],
    *,
    source_name: str,
    config: ChatChunkConfig | None = None,
) -> list[ChatChunkPlan]:
    """把同一批聊天消息排成有序、无重叠的块与消息映射。

    约束：
    - 所有消息必须属于同一 user_id / kb_id / source_id / doc_id；
    - 消息按 sent_at、seq 排序，组内保序；
    - 普通消息可共享一个块，position 从 0 递增；
    - 超过 max_chars 的长消息会拆成多个独立块，每块仍关联同一 msg_id；
    - 长消息段不会与别的消息混块，服务层可安全地用块文本作为该段摘录；
    - 多消息块中每条消息都有独立 excerpt、body_start/body_end、
      chunk_start/chunk_end 和 position。
    - 偏移量均为 Python 字符偏移，不是字节偏移。
    """

    cfg = config or ChatChunkConfig()
    if not isinstance(source_name, str) or not source_name.strip():
        raise ContractError("INVALID_SOURCE", "来源名称不能为空")

    rows = [_validate_message(row, ordinal) for ordinal, row in enumerate(messages, 1)]
    if not rows:
        return []

    scopes = {
        (row["user_id"], row["kb_id"], row["source_id"], row["doc_id"])
        for row in rows
    }
    if len(scopes) != 1:
        raise ContractError(
            "SCOPE_MISMATCH",
            "一批聊天只能属于同一用户、知识库、来源和批次",
        )

    msg_ids = [row["msg_id"] for row in rows]
    if len(set(msg_ids)) != len(msg_ids):
        raise ContractError("DUPLICATE_MESSAGE", "同一批消息的 msg_id 必须唯一")

    rows.sort(key=lambda row: (row["sent_at"], row["seq"], row["msg_id"]))
    scope = rows[0]

    chunks: list[ChatChunkPlan] = []
    current: list[ChatChunkMessage] = []
    current_chars = 0

    def flush() -> None:
        nonlocal current_chars
        if not current:
            return
        offset = 0
        texts: list[str] = []
        links: list[ChatChunkMessage] = []
        for item in current:
            if texts:
                offset += len(cfg.separator)
            start = offset
            offset += len(item.excerpt)
            texts.append(item.excerpt)
            links.append(replace(item, chunk_start=start, chunk_end=offset))
        chunks.append(
            ChatChunkPlan(
                user_id=scope["user_id"],
                kb_id=scope["kb_id"],
                doc_id=scope["doc_id"],
                source_id=scope["source_id"],
                source=source_name,
                chunk_index=len(chunks),
                text=cfg.separator.join(texts),
                messages=tuple(links),
            )
        )
        current.clear()
        current_chars = 0

    for row in rows:
        body = row["body"]
        if len(body) > cfg.max_chars:
            flush()
            for part_index, start in enumerate(range(0, len(body), cfg.max_chars)):
                end = min(start + cfg.max_chars, len(body))
                excerpt = body[start:end]
                chunks.append(
                    ChatChunkPlan(
                        user_id=scope["user_id"],
                        kb_id=scope["kb_id"],
                        doc_id=scope["doc_id"],
                        source_id=scope["source_id"],
                        source=source_name,
                        chunk_index=len(chunks),
                        text=excerpt,
                        messages=(
                            ChatChunkMessage(
                                msg_id=row["msg_id"],
                                sender=row["sender"],
                                sent_at=row["sent_at"],
                                position=0,
                                excerpt=excerpt,
                                body_start=start,
                                body_end=end,
                                chunk_start=0,
                                chunk_end=len(excerpt),
                                part_index=part_index,
                                is_partial=True,
                            ),
                        ),
                    )
                )
            continue

        if current:
            previous = current[-1]
            gap_exceeded = (
                cfg.gap_seconds is not None
                and (row["sent_at"] - previous.sent_at).total_seconds()
                > cfg.gap_seconds
            )
            would_overflow = (
                current_chars + len(cfg.separator) + len(body) > cfg.max_chars
            )
            if (
                len(current) >= cfg.max_messages
                or gap_exceeded
                or would_overflow
            ):
                flush()

        if current:
            current_chars += len(cfg.separator)
        current.append(
            ChatChunkMessage(
                msg_id=row["msg_id"],
                sender=row["sender"],
                sent_at=row["sent_at"],
                position=len(current),
                excerpt=body,
                body_start=0,
                body_end=len(body),
                chunk_start=0,
                chunk_end=len(body),
                part_index=0,
                is_partial=False,
            )
        )
        current_chars += len(body)

    flush()
    return chunks


def _validate_message(row: Mapping[str, Any], ordinal: int) -> dict[str, Any]:
    if not isinstance(row, Mapping):
        raise ContractError("INVALID_MESSAGE", f"第 {ordinal} 条消息不是映射")

    def required(field: str) -> Any:
        if field not in row:
            raise ContractError(
                "INVALID_MESSAGE", f"第 {ordinal} 条消息缺少 {field}"
            )
        return row[field]

    user_id = _text(required("user_id"), "user_id", ordinal)
    kb_id = _text(required("kb_id"), "kb_id", ordinal)
    source_id = _text(required("source_id"), "source_id", ordinal)
    doc_id = _text(required("doc_id"), "doc_id", ordinal)
    msg_id = _text(required("msg_id"), "msg_id", ordinal)
    sender = _text(required("sender"), "sender", ordinal, max_length=255)
    body = required("body")
    if not isinstance(body, str) or not body.strip():
        raise ContractError("INVALID_MESSAGE", f"第 {ordinal} 条消息正文为空")

    seq = required("seq")
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 1:
        raise ContractError("INVALID_MESSAGE", f"第 {ordinal} 条消息 seq 必须为正整数")

    sent_at = required("sent_at")
    if (
        not isinstance(sent_at, datetime)
        or sent_at.tzinfo is None
        or sent_at.utcoffset() is None
    ):
        raise ContractError(
            "INVALID_MESSAGE", f"第 {ordinal} 条消息 sent_at 必须带时区"
        )

    return {
        "user_id": user_id,
        "kb_id": kb_id,
        "source_id": source_id,
        "doc_id": doc_id,
        "msg_id": msg_id,
        "sender": sender,
        "body": body,
        "seq": seq,
        "sent_at": sent_at,
    }


def _text(value: Any, field: str, ordinal: int, *, max_length: int | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractError("INVALID_MESSAGE", f"第 {ordinal} 条消息 {field} 为空")
    if max_length is not None and len(value) > max_length:
        raise ContractError(
            "INVALID_MESSAGE",
            f"第 {ordinal} 条消息 {field} 超过 {max_length} 字符",
        )
    return value
