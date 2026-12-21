from app.contracts import (
    Analysis,
    ChatFilters,
    ChatMessage,
    ChatReader,
    ContractError,
    DocumentKey,
    Evidence,
    Mode,
    ReportDraft,
    Scope,
    Suggestion,
)
from app.rag.qa import local_evidence

from .analysis import summarize
from .reports import render
from .suggestions import suggest
from .tools.search import search


class AgentService:
    def __init__(self, rag, documents, reader: ChatReader | None = None):
        self.reader = reader
        self.rag, self.documents = rag, documents

    def suggest_tasks(self, rows: list[ChatMessage]) -> list[Suggestion]:
        return suggest(rows)

    async def analyze_chat(self, scope: Scope, filters: ChatFilters) -> Analysis:
        if self.reader is None:
            raise ContractError("INDEX_UNAVAILABLE", "未配置聊天读取")
        rows = self.reader.select(scope, filters)
        if not rows:
            raise ContractError("NO_EVIDENCE", "时间范围内无聊天消息")
        return dict(
            kb_id=scope["kb_id"],
            source_id=filters["source_id"],
            **summarize([{"text": r["body"], "page": None} for r in rows]),
        )

    async def collect(self, scope: Scope, query: str, web_query: str) -> Evidence:
        evidence = local_evidence(self.rag.retrieve(scope, query))
        evidence["sources"].append(search(web_query, len(evidence["sources"]) + 1))
        return evidence

    async def analyze(self, key: DocumentKey) -> Analysis:
        return dict(
            kb_id=key["kb_id"],
            doc_id=key["doc_id"],
            **summarize(self.documents.read_document(key)),
        )

    async def build_report(
        self, scope: Scope, topic: str, mode: Mode, filters: ChatFilters | None = None
    ) -> ReportDraft:
        if filters is not None and mode != "local":
            raise ContractError("VALIDATION_ERROR", "聊天报告仅支持本地检索")
        evidence = (
            await self.collect(scope, topic, topic)
            if mode == "hybrid"
            else local_evidence(
                self.rag.retrieve(scope, topic, filters=filters), filters
            )
        )
        if not evidence["sources"]:
            raise ContractError("NO_EVIDENCE", "没有可用资料")
        return dict(evidence, markdown=render(topic, evidence["sources"]))

    def export_markdown(self, markdown: str) -> bytes:
        return markdown.encode("utf8")
