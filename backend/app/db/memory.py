from app.contracts import Chunk, ContractError, DocumentKey, Scope
from app.core.config import now, uid


def require(value, code="NOT_FOUND", message="资源不存在或不可访问"):
    if not value:
        raise ContractError(code, message)


class MemoryRepository:
    """仅用于单进程本地联调。每个用户独立一个实例。"""

    def __init__(self, username):
        self.user = dict(user_id=uid(), username=username, created_at=now())
        self.kbs, self.docs, self.chats, self.reports = {}, {}, {}, {}
        self.messages, self.files, self.chunks = {}, {}, {}

    def scope(self, kb_id):
        require(kb_id in self.kbs)
        return dict(user_id=self.user["user_id"], kb_id=kb_id)

    def key(self, doc_id):
        require(doc_id in self.docs)
        return dict(self.scope(self.docs[doc_id]["kb_id"]), doc_id=doc_id)

    def begin_index(self, key: DocumentKey, chunks: list[Chunk]) -> None:
        require(key == self.key(key["doc_id"]))
        require(all(all(c[k] == v for k, v in key.items()) for c in chunks))
        self.docs[key["doc_id"]]["status"] = "indexing"
        self.chunks[key["doc_id"]] = chunks

    def ready_chunks(self, scope: Scope) -> list[Chunk]:
        require(scope == self.scope(scope["kb_id"]))
        return [
            c
            for d in self.docs.values()
            if d["kb_id"] == scope["kb_id"] and d["status"] == "ready"
            for c in self.chunks[d["doc_id"]]
        ]

    def storage_key(self, key: DocumentKey) -> str:
        require(key == self.key(key["doc_id"]))
        return key["doc_id"]
