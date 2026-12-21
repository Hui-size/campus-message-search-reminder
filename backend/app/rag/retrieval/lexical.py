import logging
from functools import lru_cache


@lru_cache(maxsize=1)
def tokenizer():
    import jieba

    jieba.setLogLevel(logging.WARNING)
    segmenter = jieba.Tokenizer()
    segmenter.initialize()
    return segmenter


def tokenize(text):
    return [w for w in tokenizer().cut(text.lower()) if w.isalnum()]


def bm25(chunks, query, *, chat=False):
    from rank_bm25 import BM25Okapi

    tokens = tokenize(query)
    corpus = [tokenize(c["text"]) for c in chunks]
    if not tokens or not any(corpus):
        return []
    if chat:
        # Tiny date windows often contain only one message. Zero delta keeps nonmatches at zero.
        from rank_bm25 import BM25Plus

        scores = BM25Plus(corpus, delta=0).get_scores(tokens)
    else:
        scores = BM25Okapi(corpus).get_scores(tokens)
    indices = sorted(range(len(chunks)), key=lambda i: -scores[i])
    return [chunks[i]["chunk_id"] for i in indices if scores[i] > 0][:10]
