from app.agent.workflow import AgentService
from app.contracts import ContractError
from app.core.config import now
from app.db.memory import MemoryRepository, require
from app.documents.pipeline import DocumentService
from app.rag.qa import RagService
from app.services.inbox import Inbox
from app.services.reminders import Reminders


class Workspace:
    def __init__(self, username, *, rag_factory=RagService):
        self.repo = MemoryRepository(username)
        self.inbox = Inbox(self.repo)
        self.rag = rag_factory(self.repo, self.inbox)
        self.turn_filters = {}
        self.documents = DocumentService(self.repo, self.rag)
        self.reminders = Reminders(self.inbox)
        self.agent = AgentService(
            self.rag, self.documents, self.inbox, reminders=self.reminders
        )
        self.busy = set()

    def import_chat(self, kb, source, text):
        doc = self.inbox.import_text(kb, source, text, pending=True)
        self.index_chat(doc["doc_id"])
        return doc

    def index_chat(self, doc_id):
        key = self.repo.key(doc_id)
        stored = self.repo.docs[doc_id]
        stored.update(status="indexing", error_code=None, error_message=None)
        try:
            chunks = self.inbox.batch_chunks(key)
            count = self.rag.index_documents(key, chunks)
            if count != len(chunks):
                raise ContractError("INDEX_UNAVAILABLE", "聊天分块写入数量不一致")
        except ContractError as exc:
            stored.update(
                status="failed",
                error_code=exc.code,
                error_message=exc.message,
                updated_at=now(),
            )
            raise
        stored.update(status="ready", updated_at=now())

    def process(self, key):
        doc = self.repo.docs[key["doc_id"]]
        doc.update(status="parsing", error_code=None, error_message=None)
        try:
            self.documents.ingest(key)
            doc.update(status="ready")
        except ContractError as e:
            doc.update(status="failed", error_code=e.code, error_message=e.message)
        doc.update(updated_at=now())

    def _source_docs(self, kb, source):
        self.inbox.source(kb, source)
        docs = [key for key, (sid, _) in self.inbox.batches.items() if sid == source]
        for key in docs:
            row = self.repo.docs[key]
            require(row["kb_id"] == kb)
            require(row["status"] in ("ready", "failed"), "BUSY", "聊天记录处理中，请稍后再试")
        return docs

    def rename_source(self, kb, source, name):
        docs = self._source_docs(kb, source)
        group = self.inbox.sources[source]
        group["name"] = name
        for key in docs:
            self.repo.docs[key].update(filename=f"聊天记录 · {name}.txt", updated_at=now())
        ids = set(docs)
        for chunk in self.inbox.indices.values():
            if chunk["doc_id"] in ids:
                chunk["source"] = name
        return dict(group, doc_ids=docs)

    def purge_source(self, kb, source, drop):
        docs = self._source_docs(kb, source)
        for key in docs:
            self.rag.delete_document(self.repo.key(key))
        for key in docs:
            self.inbox.remove(key)
            del self.repo.docs[key]
        if drop:
            del self.inbox.sources[source]
        return {"deleted": True}

    def remove(self, doc_id):
        if doc_id in self.inbox.batches:
            self.rag.delete_document(self.repo.key(doc_id))
            self.inbox.remove(doc_id)
        else:
            self.documents.purge(self.repo.key(doc_id))
        del self.repo.docs[doc_id]
