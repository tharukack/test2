import psycopg2
from sentence_transformers import SentenceTransformer
from app.core.config import Config
import numpy as np

config = Config()

class KnowledgeBaseService:
    def __init__(self):
        self.model = SentenceTransformer(config.EMBEDDING_MODEL)
        self.conn = psycopg2.connect(config.db_url)
        self.cur = self.conn.cursor()

    def search_best_answer(self, query: str, top_k: int = 5):
        emb = self.model.encode(query)
        emb = emb / np.linalg.norm(emb)
        vector_str = "[" + ",".join(f"{x:.6f}" for x in emb) + "]"

        self.cur.execute("""
            SELECT id,question, answer, embedding <=> %s::vector AS distance
            FROM knowledge_base
            ORDER BY embedding <=> %s::vector
            LIMIT %s;
        """, (vector_str, vector_str, top_k))

        results = self.cur.fetchall()
        return [{"id": r[0], "question": r[1], "answer": r[2], "distance": r[3]} for r in results]