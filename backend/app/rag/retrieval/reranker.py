import os
from threading import Lock


class CpuReranker:
    def __init__(self):
        self.model = None
        self.lock = Lock()

    def load(self):
        with self.lock:
            if self.model is None:
                from sentence_transformers import CrossEncoder

                self.model = CrossEncoder(
                    os.getenv("RERANKER_PATH", "BAAI/bge-reranker-base"),
                    device="cpu",
                    local_files_only=True,
                )

    def score(self, query, texts):
        self.load()
        with self.lock:
            return self.model.predict(
                [(query, t) for t in texts], batch_size=2, show_progress_bar=False
            ).tolist()


shared_reranker = CpuReranker()
