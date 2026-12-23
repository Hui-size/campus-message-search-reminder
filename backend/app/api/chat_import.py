"""两种存储模式共用的聊天导入表单和 UTF-8 字节上限。"""

from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import Request, UploadFile
from pydantic import BaseModel, ValidationError
from starlette.exceptions import HTTPException

from app.contracts import ContractError

LIMIT = 2 * 1024 * 1024
TOO_LARGE = "聊天文本最多 2 MiB"


class ChatImport(BaseModel):
    kb_id: UUID
    source_id: UUID
    text: str | None = None
    file: UploadFile | None = None

    async def content(self) -> str:
        if (self.text is None) == (self.file is None):
            raise ContractError("VALIDATION_ERROR", "请粘贴文本或选择一个 TXT")
        if self.file is not None:
            if not (self.file.filename or "").lower().endswith(".txt"):
                raise ContractError("UNSUPPORTED_TYPE", "仅支持 TXT")
            raw = await self.file.read(LIMIT + 1)
        else:
            raw = self.text.encode("utf-8")
        if len(raw) > LIMIT:
            raise ContractError("FILE_TOO_LARGE", TOO_LARGE)
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ContractError("VALIDATION_ERROR", "请使用 UTF-8 编码") from exc


async def chat_form(request: Request) -> AsyncIterator[ChatImport]:
    # FastAPI 的 Form 参数会先触发默认 1 MiB 限制。仅此接口自行解析。
    # URL 编码可将每字节扩为 %XX，且解析器把字段名也计入长度。
    media = request.headers.get("content-type", "").split(";")[0].strip().lower()
    max_part = 3 * LIMIT + 32 if media == "application/x-www-form-urlencoded" else LIMIT
    try:
        async with request.form(max_files=1, max_fields=3, max_part_size=max_part) as form:
            try:
                upload = ChatImport.model_validate(dict(form))
            except ValidationError as exc:
                raise ContractError("VALIDATION_ERROR", "请检查聊天导入字段") from exc
            yield upload
    except HTTPException as exc:
        # Starlette 把两种表单的超限错误包装为 HTTP 400。
        if exc.status_code == 400 and str(exc.detail).startswith(
            ("Part exceeded maximum size", "Field exceeded maximum size")
        ):
            raise ContractError("FILE_TOO_LARGE", TOO_LARGE) from exc
        raise
