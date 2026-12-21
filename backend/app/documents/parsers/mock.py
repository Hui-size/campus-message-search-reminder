from app.db.memory import require


def parse(name, data):
    if name.lower().endswith(".pdf"):
        require(data.startswith(b"%PDF-"), "PARSE_FAILED", "PDF 文件头错误")
        return [dict(page=1, text="模拟 PDF 片段，尚未解析文件正文。")]
    text = data.decode("utf-8-sig", errors="replace").strip()
    require(text, "NO_TEXT", "未找到正文")
    return [dict(page=None, text=text)]
