import json
import time
from collections import OrderedDict
from pathlib import Path
from threading import RLock

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer

from app.core.config import Config

config = Config()
EMBEDDING_CACHE_MAX_ENTRIES = 2048
EMBEDDING_CACHE_TTL_S = 3600


class _EmbeddingCacheEntry:
    def __init__(self, vector: np.ndarray, expires_at: float):
        self.vector = vector
        self.expires_at = expires_at


class FaissStore:
    def __init__(
        self,
        *,
        local_files_only: bool = False,
        embedding_cache_max_entries: int = EMBEDDING_CACHE_MAX_ENTRIES,
        embedding_cache_ttl_s: int = EMBEDDING_CACHE_TTL_S,
    ):
        self.index = faiss.read_index(str(Path(config.INDEX_DIR) / "faiss.index"))
        self.meta = json.loads((Path(config.INDEX_DIR) / "faiss_meta.json").read_text("utf-8"))
        model_options = {"local_files_only": True, "device": "cpu"} if local_files_only else {}
        self.model = SentenceTransformer(config.EMBEDDING_MODEL, **model_options)
        self._embedding_cache_max_entries = max(1, int(embedding_cache_max_entries))
        self._embedding_cache_ttl_s = max(0, int(embedding_cache_ttl_s))
        self._embedding_cache: OrderedDict[str, _EmbeddingCacheEntry] = OrderedDict()
        self._embedding_cache_lock = RLock()

    def _normalise_embedding_query(self, query: str) -> str:
        return " ".join((query or "").strip().lower().split())

    def _embedding_cache_key(self, normalized_query: str) -> str:
        return f"{config.EMBEDDING_MODEL}|{normalized_query}"

    def _get_cached_embedding(self, key: str, now: float) -> np.ndarray | None:
        with self._embedding_cache_lock:
            entry = self._embedding_cache.get(key)
            if entry is None:
                return None

            if entry.expires_at <= now:
                self._embedding_cache.pop(key, None)
                return None

            self._embedding_cache.move_to_end(key)
            return entry.vector.copy()

    def _set_cached_embedding(self, key: str, vector: np.ndarray, now: float) -> None:
        if self._embedding_cache_ttl_s <= 0:
            return

        expires_at = now + self._embedding_cache_ttl_s
        with self._embedding_cache_lock:
            self._embedding_cache[key] = _EmbeddingCacheEntry(vector.copy(), expires_at)
            self._embedding_cache.move_to_end(key)
            while len(self._embedding_cache) > self._embedding_cache_max_entries:
                self._embedding_cache.popitem(last=False)

    def embed_query_array(self, query: str) -> np.ndarray:
        normalized_query = self._normalise_embedding_query(query)
        key = self._embedding_cache_key(normalized_query)
        now = time.monotonic()
        cached = self._get_cached_embedding(key, now)
        if cached is not None:
            return cached

        encoded = self.model.encode([normalized_query], normalize_embeddings=True)
        vector = np.asarray(encoded[0], dtype="float32")
        self._set_cached_embedding(key, vector, now)
        return vector.copy()

    def embed_query(self, query: str) -> list[float]:
        return self.embed_query_array(query).tolist()

    def search(self, query: str, k=10):
        qvec = np.ascontiguousarray(
            np.expand_dims(self.embed_query_array(query), axis=0),
            dtype="float32",
        )
        scores, idxs = self.index.search(qvec, k)
        out = []
        for score, i in zip(scores[0], idxs[0]):
            if i == -1: 
                continue
            out.append((self.meta[i], float(score)))
        return out
