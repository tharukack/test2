import pickle
from pathlib import Path
from app.core.config import Config

config = Config()

class BM25Store:
    def __init__(self):
        payload = pickle.load(open(Path(config.INDEX_DIR) / "bm25.pkl", "rb"))
        self.bm25 = payload["bm25"]
        self.texts = payload["texts"]

    def search(self, query: str, k=10):
        tokens = query.lower().split()
        scores = self.bm25.get_scores(tokens)
        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)[:k]
        return [(i, float(s)) for i, s in ranked]