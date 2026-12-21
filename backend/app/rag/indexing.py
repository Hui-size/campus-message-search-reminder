from app.contracts import DocumentKey, Chunk
from app.db.memory import require


class MockIndex:
    def __init__(self, repo):
        self.repo = repo

    def index_documents(self, key: DocumentKey, chunks: list[Chunk]) -> int:
        require(key == self.repo.key(key["doc_id"]))
        return len(chunks)

    def delete_document(self, key: DocumentKey) -> None:
        require(key == self.repo.key(key["doc_id"]))
