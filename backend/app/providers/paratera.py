"""OpenAI 兼容的并行云适配器。仅显式构造时读取环境变量。"""

import logging
import os
import time
from collections.abc import AsyncIterator
from email.utils import parsedate_to_datetime
from threading import Lock

from httpx import HTTPError
from openai import OpenAIError, RateLimitError

from app.contracts import ContractError


def retry_seconds(headers, fallback):
    try:
        if "retry-after-ms" in headers:
            return max(1, float(headers["retry-after-ms"]) / 1000)
        value = headers["retry-after"]
        try:
            return max(1, float(value))
        except ValueError:
            return max(1, parsedate_to_datetime(value).timestamp() - time.time())
    except (KeyError, ValueError, TypeError, OverflowError):
        return fallback


class Paratera:
    def __init__(self, *, http_clients=None):
        from dotenv import dotenv_values
        from langchain_openai import ChatOpenAI, OpenAIEmbeddings

        path = os.getenv("RAG_ENV")
        private = dotenv_values(path, interpolate=False) if path else {}

        def required(name):
            value = (os.getenv(name) or private.get(name) or "").strip()
            if not value:
                raise ContractError("MODEL_UNAVAILABLE", f"缺少模型配置 {name}")
            return value

        common = {
            "api_key": required("PARATERA_API_KEY"),
            "base_url": required("PARATERA_BASE_URL"),
            "max_retries": 0,
        }
        if http_clients:
            common.update(http_client=http_clients[0], http_async_client=http_clients[1])
        self._import_lock = Lock()
        self._next_request = 0.0
        self._interval = 1.25
        self.encoder = OpenAIEmbeddings(
            model=required("EMBEDDING_MODEL"),
            check_embedding_ctx_length=False,
            chunk_size=8,
            request_timeout=25,
            **common,
        )
        model = required("DEEPSEEK_MODEL")
        self.chat = ChatOpenAI(model=model, timeout=45, max_tokens=512, **common)
        # This endpoint can exhaust the short answer budget before emitting text.
        if model.casefold() == "deepseek-v4.1-flash":
            self.chat = self.chat.bind(extra_body={"thinking": {"type": "disabled"}})

    def embed_sync(self, texts: list[str]) -> list[list[float]]:
        return self.encoder.embed_documents(texts)

    def embed_import(self, texts: list[str]) -> list[list[float]]:
        result = []
        for start in range(0, len(texts), self.encoder.chunk_size):
            batch = texts[start:start + self.encoder.chunk_size]
            with self._import_lock:
                result.extend(self._embed_batch(batch))
        return result

    def _embed_batch(self, batch):
        # A later import should not inherit a slow schedule indefinitely.
        if time.monotonic() - self._next_request > 300:
            self._interval = 1.25
        for attempt in range(5):
            wait = self._next_request - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._next_request = time.monotonic() + self._interval
            try:
                return self.encoder.embed_documents(batch)
            except RateLimitError as exc:
                quota_codes = ("insufficient_quota", "billing_hard_limit_reached",
                               "insufficient_balance")
                if exc.code in quota_codes or exc.type in quota_codes:
                    raise ContractError(
                        "MODEL_UNAVAILABLE",
                        "云端向量服务额度不足，请检查余额或配额后重试",
                    ) from None
                delay = retry_seconds(exc.response.headers, min(60, 15 * 2**attempt))
                self._interval = min(8.0, self._interval * 1.5)
                if attempt == 4 or delay > 120:
                    raise ContractError(
                        "MODEL_UNAVAILABLE",
                        "云端向量服务限流，请稍后重试。若反复失败，请检查服务配额和余额",
                    ) from None
                logging.getLogger(__name__).warning(
                    "Embedding HTTP 429: retry %d/4 after %.1fs", attempt + 1, delay
                )
                self._next_request = time.monotonic() + delay

    async def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            return await self.encoder.aembed_documents(texts)
        except (OpenAIError, HTTPError, TimeoutError, ValueError) as exc:
            logging.getLogger(__name__).warning(
                "Embedding failed: %s", type(exc).__name__
            )
            raise ContractError("MODEL_UNAVAILABLE", "向量服务不可用") from None

    async def stream(self, prompt: str) -> AsyncIterator[str]:
        try:
            async for part in self.chat.astream(prompt):
                if isinstance(part.content, str) and part.content:
                    yield part.content
        except (OpenAIError, HTTPError, TimeoutError, ValueError) as exc:
            logging.getLogger(__name__).warning(
                "Chat stream failed: %s", type(exc).__name__
            )
            raise ContractError("MODEL_UNAVAILABLE", "生成服务不可用") from None
