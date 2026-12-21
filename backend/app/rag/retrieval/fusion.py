def rrf(*rankings: list[str], k: int = 60, limit: int = 10) -> dict[str, float]:
    """按唯一分块 ID 融合，平分时保留首次出现的顺序。"""
    scores = {}
    for ranking in rankings:
        for rank, cid in enumerate(dict.fromkeys(ranking), start=1):
            scores[cid] = scores.get(cid, 0.0) + 1 / (k + rank)
    ordered = sorted(scores, key=scores.get, reverse=True)
    return {cid: scores[cid] for cid in ordered[:limit]}
