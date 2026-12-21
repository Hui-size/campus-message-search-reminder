def summarize(pages):
    text = "\n".join(p["text"] for p in pages)
    return dict(
        summary="模拟摘要 · " + text[:120], keywords=["示例"], key_points=[text[:50]]
    )
