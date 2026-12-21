from app.agent.workflow import AgentService
from app.db.memory import MemoryRepository
from app.documents.pipeline import DocumentService
from app.rag.qa import RagService
from app.contracts import ContractError
from app.core.config import now


class Workspace:
    def __init__(self, username):
        self.repo = MemoryRepository(username)
        self.rag = RagService(self.repo)
        self.documents = DocumentService(self.repo, self.rag)
        self.agent = AgentService(self.rag, self.documents)
        self.busy = set()

    def process(self, key):
        doc = self.repo.docs[key["doc_id"]]
        doc.update(status="parsing", error_code=None, error_message=None)
        try:
            self.documents.ingest(key)
            doc.update(status="ready")
        except ContractError as e:
            doc.update(status="failed", error_code=e.code, error_message=e.message)
        doc.update(updated_at=now())

    def remove(self, doc_id):
        self.documents.purge(self.repo.key(doc_id))
        del self.repo.docs[doc_id]
