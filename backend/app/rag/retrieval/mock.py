def rank(chunks, query, top_k):
    # 仅模拟召回顺序和分数，不代表真实相关性。
    ordered = sorted(chunks, key=lambda c: query not in c["text"])
    return [
        dict(chunk=c, rrf_score=2 / (61 + i), rerank_score=0.9)
        for i, c in enumerate(ordered[:top_k])
    ]
