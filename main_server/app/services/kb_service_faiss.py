import json
import logging
import numpy as np
import faiss
from fastapi import FastAPI
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer
from app.core.config import Config


config = Config()
logger = logging.getLogger(__name__)

class KnowledgeBaseService:
    def __init__(self):
        logger.info("Loading BGE-Large model")
        self.model = SentenceTransformer("BAAI/bge-large-en-v1.5")
        logger.info("Loading FAISS index")
        self.index = faiss.read_index("knowledge_base/faiss_data/kb.index")
        logger.info("Loading KB metadata")
        with open("knowledge_base/faiss_data/kb_meta.json") as f:
            self.meta = json.load(f)
        self.model.max_seq_length = 512

    def embed(self,text):
        return self.model.encode(text, normalize_embeddings=True)

    def search_best_answer(self, query: str, top_k: int = 3):
        q = "question: " + query.lower().strip()
        q_emb = self.embed(q).astype("float32")
        q_emb = np.expand_dims(q_emb, axis=0)

        scores, idxs = self.index.search(q_emb, top_k)

        results = []
        for score, i in zip(scores[0], idxs[0]):
            results.append({
                "id": self.meta["ids"][i],
                "question": self.meta["questions"][i],
                "answer": self.meta["answers"][i],
                "score": float(score)
            })
        return results
