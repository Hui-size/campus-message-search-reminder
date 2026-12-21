"""OpenAI 兼容的并行云适配器。仅显式构造时读取环境变量。"""

import logging
import os
from collections.abc import AsyncIterator

from httpx import HTTPError
from openai import OpenAIError

from app.contracts import ContractError


class Paratera:
    def __init__(self):
        from langchain_openai import ChatOpenAI, OpenAIEmbeddings

        common = {
            "api_key": os.environ["PARATERA_API_KEY"],
            "base_url": os.environ["PARATERA_BASE_URL"],
            "max_retries": 0,
        }
        self.encoder = OpenAIEmbeddings(
            model=os.environ["EMBEDDING_MODEL"],
            check_embedding_ctx_length=False,
            chunk_size=8,
            request_timeout=25,
            **common,
        )
        self.chat = ChatOpenAI(
            model=os.environ["DEEPSEEK_MODEL"], timeout=45, max_tokens=512, **common
        )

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
