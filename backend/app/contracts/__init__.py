"""v2.0.0 | Python 3.11+ | shared types."""

from datetime import datetime
from typing import AsyncIterator, BinaryIO, Literal, NotRequired, Protocol, TypedDict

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


class ParsedMessage(TypedDict):
    seq: int
    sender: str
    sent_at: datetime
    body: str


class ChatParser(Protocol):
    def __call__(self, text: str) -> list[ParsedMessage]: ...


class MessageSourceInput(TypedDict):
    kb_id: str
    name: str
    kind: Literal["group", "direct"]
    timezone: NotRequired[Literal["Asia/Shanghai"]]


class MessageSource(Scope):
    source_id: str
    name: str
    kind: Literal["group", "direct"]
    timezone: Literal["Asia/Shanghai"]
    doc_ids: NotRequired[list[str]]


class ChatMessage(DocumentKey):
    source_id: str
    msg_id: str
    seq: int
    sender: str
    sent_at: str
    body: str


class ChatContext(TypedDict):
    focus_id: str
    messages: list[ChatMessage]


class ChatFilters(TypedDict):
    source_id: str
    sender: NotRequired[str]
    start_at: NotRequired[str]
    end_at: NotRequired[str]


class ChunkMessage(DocumentKey):
    chunk_id: str
    msg_id: str
    position: int


class ChatSource(TypedDict):
    type: Literal["chat"]
    ref: int
    source_id: str
    source: str
    msg_id: str
    doc_id: str
    chunk_id: str
    sender: str
    sent_at: str
    excerpt: str


class SuggestionInput(TypedDict):
    kb_id: str
    source_id: str
    msg_ids: list[str]


class TaskFields(TypedDict):
    title: str
    assignee: str
    location: str
    evidence_ids: list[str]


class Suggestion(TaskFields):
    due_at: str | None
    remind_at: str | None
    needs_review: bool
    reason: str


class ReminderInput(TypedDict):
    kb_id: str
    request_id: str
    title: str
    assignee: NotRequired[str]
    location: NotRequired[str]
    due_at: str
    remind_at: str
    evidence_ids: list[str]
    confirm_past: NotRequired[bool]


class ReminderPatch(TypedDict):
    version: int
    title: NotRequired[str]
    assignee: NotRequired[str]
    location: NotRequired[str]
    due_at: NotRequired[str]
    remind_at: NotRequired[str]
    read: NotRequired[Literal[True]]
    status: NotRequired[Literal["completed", "cancelled"]]
    confirm_past: NotRequired[bool]


class Reminder(TaskFields):
    kb_id: str
    request_id: str
    reminder_id: str
    status: Literal["pending", "completed", "cancelled"]
    version: int
    due_at: str
    remind_at: str
    read_at: str | None
    is_due: bool
    overdue: bool
    source_missing: bool


class QuestionFilters(ChatFilters):
    additional_source_ids: NotRequired[list[str]]
    include_attachments: NotRequired[bool]


class ChatInput(TypedDict):
    kb_id: str
    conversation_id: str
    question: str
    mode: Mode
    filters: NotRequired[QuestionFilters]


class AnalyzeInput(TypedDict):
    kb_id: str
    doc_id: NotRequired[str]
    source_id: NotRequired[str]
    start_at: NotRequired[str]
    end_at: NotRequired[str]


class ReportInput(TypedDict):
    kb_id: str
    topic: str
    mode: Mode
    source_id: NotRequired[str]
    start_at: NotRequired[str]
    end_at: NotRequired[str]


class Hit(TypedDict):
    chat: NotRequired[ChatSource]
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


Source = LocalSource | WebSource | ChatSource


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
    doc_id: NotRequired[str]
    source_id: NotRequired[str]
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


class ChatReader(Protocol):
    def select(self, scope: Scope, filters: ChatFilters) -> list[ChatMessage]: ...
    def candidates(
        self, scope: Scope, filters: ChatFilters
    ) -> list[tuple[Chunk, ChatSource]]: ...


class RAG(Protocol):
    def index_documents(self, key: DocumentKey, chunks: list[Chunk]) -> int: ...
    def delete_document(self, key: DocumentKey) -> None: ...
    def retrieve(
        self,
        scope: Scope,
        query: str,
        top_k: int = 3,
        filters: ChatFilters | None = None,
    ) -> list[Hit]: ...
    async def rewrite(self, question: str, history: list[HistoryItem]) -> str: ...
    def answer_stream(
        self, question: str, history: list[HistoryItem], evidence: Evidence
    ) -> AsyncIterator[str]: ...


class Agent(Protocol):
    def suggest_tasks(self, rows: list[ChatMessage]) -> list[Suggestion]: ...
    async def analyze_chat(self, scope: Scope, filters: ChatFilters) -> Analysis: ...
    async def collect(self, scope: Scope, query: str, web_query: str) -> Evidence: ...
    async def analyze(self, key: DocumentKey) -> Analysis: ...
    async def build_report(
        self, scope: Scope, topic: str, mode: Mode, filters: ChatFilters | None = None
    ) -> ReportDraft: ...
    def export_markdown(self, markdown: str) -> bytes: ...
