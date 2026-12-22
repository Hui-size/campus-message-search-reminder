"""附件解析入口。

文件名沿用 ``mock`` 仅为兼容现有调用方；PDF 已改为提取真实文字层，
TXT/Markdown 继续按 UTF-8 文本读取。本模块不做鉴权，scope 由服务层持有。
"""

from app.contracts import ContractError
from app.db.memory import require
from app.documents.parsers.pdf import parse_pdf


def parse(name, data):
    if name.lower().endswith(".pdf"):
        return parse_pdf(data)
    try:
        text = data.decode("utf-8-sig").strip()
    except UnicodeDecodeError as exc:
        raise ContractError("PARSE_FAILED", "TXT/MD 必须使用 UTF-8 编码") from exc
    require(text, "NO_TEXT", "未找到正文")
    return [dict(page=None, text=text)]
