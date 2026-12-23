"""普通 PDF 正文解析：按页提取文字并保留真实页码。

只处理带文字层的普通 PDF：扫描件（只有图片）和空白 PDF 返回 ``NO_TEXT``，
结构损坏返回 ``PARSE_FAILED``。设置了打开密码的 PDF 无法解析；仅设置权限
密码（打开密码为空）的 PDF 仍按普通 PDF 读取。绝不返回“模拟片段”之类的
编造内容；调用方会把文档标记为 failed 并允许重试。

本模块不读取登录态、不判断资源归属，scope 由服务层持有。
"""

from __future__ import annotations

from io import BytesIO

from app.contracts import ContractError, Page

HEADER = b"%PDF-"
# PDF 规范允许头部前面有少量字节，这里只在开头 1 KiB 内查找。
HEADER_WINDOW = 1024
MAX_PAGES = 2000


def parse_pdf(data: bytes) -> list[Page]:
    """返回按页码升序的页面列表，跳过没有文字的空页。"""

    blob = bytes(data or b"")
    if not blob:
        raise ContractError("EMPTY_FILE", "文件为空")
    if HEADER not in blob[:HEADER_WINDOW]:
        raise ContractError("PARSE_FAILED", "PDF 文件头错误")

    reader = _reader(blob)
    _unlock(reader)
    pages = _pages(reader)

    found: list[Page] = []
    for number in range(1, len(pages) + 1):
        try:
            raw = pages[number - 1].extract_text() or ""
        except Exception as exc:  # 单页损坏也要报出页码，方便定位
            raise ContractError(
                "PARSE_FAILED", f"PDF 第 {number} 页正文解析失败"
            ) from exc
        text = clean_text(raw)
        if text:
            found.append(dict(page=number, text=text))
    if not found:
        raise ContractError(
            "NO_TEXT", "PDF 没有可提取的文字，可能是扫描件或空白页面"
        )
    return found


def _reader(blob: bytes):
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # 依赖缺失时给出可执行的提示，而不是 ImportError
        raise ContractError(
            "PARSE_FAILED", "缺少 PDF 解析依赖 pypdf，请联系后端安装"
        ) from exc
    try:
        return PdfReader(BytesIO(blob))
    except Exception as exc:
        raise ContractError("PARSE_FAILED", "PDF 结构损坏，无法解析") from exc


def _unlock(reader) -> None:
    """仅尝试空密码；需要打开密码的文件明确失败，不会尝试猜测密码。"""

    if not getattr(reader, "is_encrypted", False):
        return
    try:
        unlocked = reader.decrypt("")
    except Exception as exc:
        raise ContractError("PARSE_FAILED", "PDF 已加密，无法解析正文") from exc
    if not unlocked:
        raise ContractError("PARSE_FAILED", "PDF 已加密，无法解析正文")


def _pages(reader):
    try:
        pages = reader.pages
        total = len(pages)
    except Exception as exc:
        raise ContractError("PARSE_FAILED", "PDF 结构损坏，无法解析") from exc
    if total == 0:
        raise ContractError("NO_TEXT", "PDF 没有页面")
    if total > MAX_PAGES:
        raise ContractError("PARSE_FAILED", f"PDF 页数超过 {MAX_PAGES} 页")
    return pages


def clean_text(raw: str) -> str:
    """统一换行、去掉行尾空白和多余空行，正文内容本身不改写。"""

    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    result: list[str] = []
    for line in lines:
        if not line and result and not result[-1]:
            continue
        result.append(line)
    return "\n".join(result).strip()
