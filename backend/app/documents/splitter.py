from app.core.config import uid


def split(key, source, pages):
    result = []
    for page in pages:
        text = page["text"].strip()
        for start in range(0, len(text), 400):
            result.append(
                dict(
                    key,
                    chunk_id=uid(),
                    chunk_index=len(result),
                    text=text[start : start + 500],
                    source=source,
                    page=page["page"],
                )
            )
            if start + 500 >= len(text):
                break
    return result
