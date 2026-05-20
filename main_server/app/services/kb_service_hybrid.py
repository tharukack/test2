import json
import numpy as np
import faiss
from fastapi import FastAPI
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer
from app.core.config import Config
from app.services.retrieval.faiss_store import FaissStore
from app.services.retrieval.bm25_store import BM25Store
from app.services.retrieval.hybrid import rrf_fuse


config = Config()

faiss_store = FaissStore()
bm25_store = BM25Store()
meta = faiss_store.meta

class KnowledgeBaseService:

    ##later implementation without llm

    # def choose_answer(ranked, min_score=0.18, gap=0.04):
    #     """
    #     ranked: list[(meta, fused_score)]
    #     return mode, payload
    #     """
    #     if not ranked:
    #         return "none", None

    #     top_meta, top_score = ranked[0]
    #     if len(ranked) == 1:
    #         return "direct", top_meta

    #     second_score = ranked[1][1]
    #     if top_score >= min_score and (top_score - second_score) >= gap:
    #         return "direct", top_meta

    #     return "llm", [m for m, _ in ranked[:3]]

    def choose_answer(self, ranked, k):
        if not ranked:
            return []
        return ranked[:k]

    def embed_query(self, query: str) -> list[float]:
        qvec = faiss_store.model.encode([query], normalize_embeddings=True)
        return qvec[0].tolist()
    

    def search_best_answer(self, query: str, top_k: int = 5):
        dense = faiss_store.search(query, k=10)
        # sparse_idx_scores = bm25_store.search(query, k=10)

        # sparse = [(meta[i], s) for i, s in sparse_idx_scores]
        ## disable keyword search
        sparse = []
        fused_pairs = rrf_fuse(
            dense_results=dense,
            sparse_results=[(m["id"], s) for m, s in sparse],
            k=60
        )

        # fused_pairs is list[(id, fused_score)]
        id_to_meta = {m["id"]: m for m in meta}
        ranked = [(id_to_meta[id_], fscore) for id_, fscore in fused_pairs[:10]]

         # get top-3 candidates (meta + score)
        top_ranked = self.choose_answer(ranked, k=top_k)

        ## we don't think about mode for now. anyway sending to llm
        results = []
        for m, fscore in top_ranked:
            results.append({
                "id": m["id"],
                "question": m["question"],
                "score": fscore,
                "short_answer": m.get("short_answer", ""),
                "tags": m.get("tags", [])
            })

        return results
