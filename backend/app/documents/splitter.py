from app.core.config import uid

CHUNK_SIZE = 500


def split(key, source, pages):
    """按页、按固定字符数切分附件正文，块之间不重叠。

    页码沿用解析结果；没有文字的页面不会产生块，但不会改变其他页的页码。
    """

    result = []
    for page in pages:
        text = page["text"].strip()
        for start in range(0, len(text), CHUNK_SIZE):
            result.append(
                dict(
                    key,
                    chunk_id=uid(),
                    chunk_index=len(result),
                    text=text[start : start + CHUNK_SIZE],
                    source=source,
                    page=page["page"],
                )
            )
    return result
