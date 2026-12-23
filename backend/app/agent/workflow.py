import asyncio
from datetime import UTC, datetime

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
from app.core.timefmt import parse_time
from app.rag.qa import local_evidence

from . import analysis, reports
from .suggestions import suggest
from .tools.search import search


def summarize(*args, **kwargs):
    """保留旧的导入名，便于替换/测试摘要实现。"""
    return analysis.summarize(*args, **kwargs)


def render(*args, **kwargs):
    """保留旧的导入名，便于替换/测试报告实现。"""
    return reports.render(*args, **kwargs)


class AgentService:
    def __init__(self, rag, documents, reader: ChatReader | None = None, reminders=None):
        self.reader = reader
        self.rag, self.documents = rag, documents
        self.reminders = reminders
        if self.reminders is None and reader is not None:
            self.reminders = getattr(reader, "reminders", None)
            if self.reminders is None and hasattr(reader, "list_reminders"):
                self.reminders = reader

    def suggest_tasks(self, rows: list[ChatMessage]) -> list[Suggestion]:
        return suggest(rows)

    @staticmethod
    def _model_call(label, func, *args, **kwargs):
        try:
            return func(*args, **kwargs)
        except ContractError:
            raise
        except TimeoutError:
            raise ContractError("MODEL_UNAVAILABLE", f"{label}超时") from None
        except Exception:
            raise ContractError("MODEL_UNAVAILABLE", f"{label}失败") from None

    def _confirmed(self, scope: Scope, rows: list[dict]) -> list[dict]:
        """只读读取本知识库（且证据落在当前消息范围内）的已确认待办。"""
        provider = self.reminders
        if provider is None:
            return []
        if hasattr(provider, "list_reminders"):
            items = provider.list_reminders(scope["kb_id"], datetime.now(UTC))
        else:
            raw = getattr(provider, "items", {})
            items = [
                item
                for item in raw.values()
                if item.get("kb_id") == scope["kb_id"]
            ]
        selected = {row["msg_id"] for row in rows}
        result = []
        for item in items:
            evidence_ids = list(item.get("evidence_ids", []))
            if not selected.intersection(evidence_ids):
                continue
            normalized = dict(item)
            for key in ("due_at", "remind_at", "read_at"):
                value = normalized.get(key)
                if isinstance(value, datetime):
                    normalized[key] = value.isoformat()
            normalized["evidence_ids"] = evidence_ids
            result.append(normalized)
        return sorted(result, key=lambda item: (item.get("due_at") or "", item.get("title") or ""))

    @staticmethod
    def _same_moment(first, second):
        left = parse_time(first)
        right = parse_time(second)
        return left is not None and right is not None and left == right

    def _pending(self, rows: list[ChatMessage], confirmed: list[dict]) -> list[dict]:
        result = []
        for suggestion in self.suggest_tasks(rows):
            ids = set(suggestion.get("evidence_ids", []))
            title = suggestion.get("title", "")
            matched = False
            for reminder in confirmed:
                reminder_ids = set(reminder.get("evidence_ids", []))
                if not ids.intersection(reminder_ids):
                    continue
                other_title = reminder.get("title", "")
                title_matches = title == other_title or (
                    title and other_title and (title in other_title or other_title in title)
                )
                if (
                    suggestion.get("assignee")
                    and reminder.get("assignee")
                    and suggestion["assignee"] != reminder["assignee"]
                ):
                    continue
                if (
                    suggestion.get("location")
                    and reminder.get("location")
                    and suggestion["location"] != reminder["location"]
                ):
                    continue
                if suggestion.get("due_at") is not None:
                    # 截止时间变化（例如 12/25 -> 12/28）必须保留为待核实，
                    # 只有用户更新后的待办与新建议截止时间一致才算已确认。
                    # 标题可能被用户修改，截止时间一致时不再强制标题相同。
                    if not self._same_moment(suggestion["due_at"], reminder.get("due_at")):
                        continue
                else:
                    # 没有明确截止时间时，至少不能包含确认时尚未出现的新证据。
                    if not title_matches or not ids.issubset(reminder_ids):
                        continue
                matched = True
                break
            if not matched:
                result.append(suggestion)
        return result

    def _chat_sources(self, scope: Scope, filters: ChatFilters, rows: list[dict]) -> list[dict]:
        if self.reader is None:
            raise ContractError("INDEX_UNAVAILABLE", "未配置聊天读取")
        first = {}
        for _chunk, cite in self.reader.candidates(scope, filters):
            first.setdefault(cite["msg_id"], cite)
        sources = []
        for row in rows:
            cite = first.get(row["msg_id"])
            if cite is None:
                continue
            sources.append(dict(cite, ref=len(sources) + 1))
        return sources

    async def analyze_chat(self, scope: Scope, filters: ChatFilters) -> Analysis:
        if self.reader is None:
            raise ContractError("INDEX_UNAVAILABLE", "未配置聊天读取")
        rows = self.reader.select(scope, filters)
        if not rows:
            raise ContractError("NO_EVIDENCE", "时间范围内无聊天消息")
        result = self._model_call("摘要生成", summarize, rows)
        return dict(
            kb_id=scope["kb_id"],
            source_id=filters["source_id"],
            **result,
        )

    async def collect(self, scope: Scope, query: str, web_query: str) -> Evidence:
        evidence = local_evidence(await asyncio.to_thread(self.rag.retrieve, scope, query))
        evidence["sources"].append(search(web_query, len(evidence["sources"]) + 1))
        return evidence

    async def analyze(self, key: DocumentKey) -> Analysis:
        result = self._model_call(
            "摘要生成", summarize, self.documents.read_document(key)
        )
        return dict(
            kb_id=key["kb_id"],
            doc_id=key["doc_id"],
            **result,
        )

    async def build_report(
        self, scope: Scope, topic: str, mode: Mode, filters: ChatFilters | None = None
    ) -> ReportDraft:
        if filters is not None and mode != "local":
            raise ContractError("VALIDATION_ERROR", "聊天报告仅支持本地检索")

        if filters is not None:
            if self.reader is None:
                raise ContractError("INDEX_UNAVAILABLE", "未配置聊天读取")
            rows = self.reader.select(scope, filters)
            if not rows:
                raise ContractError("NO_EVIDENCE", "时间范围内无聊天消息")
            sources = self._chat_sources(scope, filters, rows)
            confirmed = self._confirmed(scope, rows)
            pending = self._pending(rows, confirmed)
            markdown = self._model_call(
                "报告生成",
                render,
                topic,
                sources,
                rows=rows,
                confirmed=confirmed,
                pending=pending,
            )
            return {"sources": sources, "warnings": [], "markdown": markdown}

        evidence = (
            await self.collect(scope, topic, topic)
            if mode == "hybrid"
            else local_evidence(await asyncio.to_thread(self.rag.retrieve, scope, topic))
        )
        if not evidence["sources"]:
            raise ContractError("NO_EVIDENCE", "没有可用资料")
        markdown = self._model_call(
            "报告生成", render, topic, evidence["sources"]
        )
        return dict(evidence, markdown=markdown)

    def export_markdown(self, markdown: str) -> bytes:
        return markdown.encode("utf8")
