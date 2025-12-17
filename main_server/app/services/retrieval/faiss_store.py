import json
from pathlib import Path
import faiss
from sentence_transformers import SentenceTransformer
from app.core.config import Config

config = Config()

class FaissStore:
    def __init__(self):
        self.index = faiss.read_index(str(Path(config.INDEX_DIR) / "faiss.index"))
        self.meta = json.loads((Path(config.INDEX_DIR) / "faiss_meta.json").read_text("utf-8"))
        self.model = SentenceTransformer(config.EMBEDDING_MODEL)

    def search(self, query: str, k=10):
        qvec = self.model.encode([query], normalize_embeddings=True)
        scores, idxs = self.index.search(qvec, k)
        out = []
        for score, i in zip(scores[0], idxs[0]):
            if i == -1: 
                continue
            out.append((self.meta[i], float(score)))
        return out