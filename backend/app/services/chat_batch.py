"""一次生成同一批次的原消息、索引块和有序映射，供两种存储共用。"""

from app.core.config import uid
from app.documents.chat_chunker import plan_chat_chunks
from app.documents.parsers.chat import parse_chat


def build_chat_batch(key, source_id, source_name, text):
    messages = [
        dict(key, **row, source_id=source_id, msg_id=uid())
        for row in parse_chat(text)
    ]
    chunks, links = [], []
    for plan in plan_chat_chunks(messages, source_name=source_name):
        chunk_id = uid()
        chunks.append(dict(
            key, chunk_id=chunk_id, chunk_index=plan.chunk_index,
            text=plan.text, page=None,
        ))
        for item in plan.messages:
            links.append(dict(
                key, chunk_id=chunk_id, msg_id=item.msg_id, position=item.position,
            ))
    return messages, chunks, links
