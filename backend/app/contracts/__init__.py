"""v1.0.0 | Python 3.11+ | shared types."""

from typing import AsyncIterator, BinaryIO, Literal, Protocol, TypedDict

Mode = Literal["local", "hybrid"]


class Scope(TypedDict):
    user_id: str
    kb_id: str


class DocumentKey(Scope):
    doc_id: str


class Chunk(DocumentKey):
    chunk_id: str
    chunk_index: int
    text: str
    source: str
    page: int | None


class Hit(TypedDict):
    chunk: Chunk
    rrf_score: float
    rerank_score: float


class LocalSource(TypedDict):
    type: Literal["local"]
    ref: int
    doc_id: str
    chunk_id: str
    source: str
    page: int | None
    excerpt: str


class WebSource(TypedDict):
    type: Literal["web"]
    ref: int
    title: str
    url: str
    summary: str


Source = LocalSource | WebSource


class Evidence(TypedDict):
    sources: list[Source]
    warnings: list[str]


class HistoryItem(TypedDict):
    role: Literal["user", "assistant"]
    content: str


class Page(TypedDict):
    page: int | None
    text: str


class StoredFile(TypedDict):
    filename: str
    storage_key: str
    sha256: str
    size_bytes: int


class Analysis(TypedDict):
    kb_id: str
    doc_id: str
    summary: str
    keywords: list[str]
    key_points: list[str]


class ReportDraft(Evidence):
    markdown: str


class ContractError(Exception):
    code: str
    message: str

    def __init__(self, code: str, message: str) -> None:
        self.code, self.message = code, message
        super().__init__(message)


class Repository(Protocol):
    def begin_index(self, key: DocumentKey, chunks: list[Chunk]) -> None: ...
    def ready_chunks(self, scope: Scope) -> list[Chunk]: ...
    def storage_key(self, key: DocumentKey) -> str: ...


class Documents(Protocol):
    def save_upload(
        self, key: DocumentKey, filename: str, file: BinaryIO
    ) -> StoredFile: ...
    def ingest(self, key: DocumentKey) -> int: ...
    def read_document(self, key: DocumentKey) -> list[Page]: ...
    def purge(self, key: DocumentKey) -> None: ...


class RAG(Protocol):
    def index_documents(self, key: DocumentKey, chunks: list[Chunk]) -> int: ...
    def delete_document(self, key: DocumentKey) -> None: ...
    def retrieve(self, scope: Scope, query: str, top_k: int = 3) -> list[Hit]: ...
    async def rewrite(self, question: str, history: list[HistoryItem]) -> str: ...
    def answer_stream(
        self, question: str, history: list[HistoryItem], evidence: Evidence
    ) -> AsyncIterator[str]: ...


class Agent(Protocol):
    async def collect(self, scope: Scope, query: str, web_query: str) -> Evidence: ...
    async def analyze(self, key: DocumentKey) -> Analysis: ...
    async def build_report(
        self, scope: Scope, topic: str, mode: Mode
    ) -> ReportDraft: ...
    def export_markdown(self, markdown: str) -> bytes: ...
