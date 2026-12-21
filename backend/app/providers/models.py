"""真实模型适配入口。模拟模式禁止发起外部请求。"""

from typing import Protocol, AsyncIterator


class ModelProvider(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
    def stream(self, prompt: str) -> AsyncIterator[str]: ...
