"""OpenAI 兼容的并行云适配器。仅显式构造时读取环境变量。"""

import logging
import os
from collections.abc import AsyncIterator

from httpx import HTTPError
from openai import OpenAIError

from app.contracts import ContractError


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
