from app.contracts import (
    Scope,
    DocumentKey,
    Analysis,
    Evidence,
    ReportDraft,
    Mode,
    ContractError,
)
from app.rag.qa import local_evidence
from .tools.search import search
from .reports import render
from .analysis import summarize


class AgentService:
    def __init__(self, rag, documents):
        self.rag, self.documents = rag, documents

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

    async def build_report(self, scope: Scope, topic: str, mode: Mode) -> ReportDraft:
        evidence = (
            await self.collect(scope, topic, topic)
            if mode == "hybrid"
            else local_evidence(self.rag.retrieve(scope, topic))
        )
        if not evidence["sources"]:
            raise ContractError("NO_EVIDENCE", "没有可用资料")
        return dict(evidence, markdown=render(topic, evidence["sources"]))

    def export_markdown(self, markdown: str) -> bytes:
        return markdown.encode("utf8")
