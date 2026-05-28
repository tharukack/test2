import importlib
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import dotenv  # noqa: F401
except ModuleNotFoundError:
    sys.modules["dotenv"] = types.SimpleNamespace(load_dotenv=lambda: None)


class _FakeIndex:
    def __init__(self):
        self.search_calls = []

    def search(self, qvec, k):
        self.search_calls.append(np.asarray(qvec).copy())
        return np.asarray([[0.99]], dtype="float32"), np.asarray([[0]], dtype="int64")


class _FakeFaiss(types.SimpleNamespace):
    def __init__(self):
        super().__init__()
        self.index = _FakeIndex()

    def read_index(self, _path):
        return self.index


class _FakeSentenceTransformer:
    instances = []

    def __init__(self, _model_name):
        self.calls = []
        _FakeSentenceTransformer.instances.append(self)

    def encode(self, texts, normalize_embeddings=True):
        self.calls.append((list(texts), normalize_embeddings))
        text = texts[0]
        if "other" in text.lower():
            return np.asarray([[0.0, 1.0, 0.0]], dtype="float32")
        return np.asarray([[1.0, 0.0, 0.0]], dtype="float32")


def _load_faiss_store_module(index_dir: str):
    fake_faiss = _FakeFaiss()
    fake_sentence_transformers = types.SimpleNamespace(
        SentenceTransformer=_FakeSentenceTransformer
    )
    modules = {
        "faiss": fake_faiss,
        "sentence_transformers": fake_sentence_transformers,
    }

    with patch.dict(sys.modules, modules):
        module = importlib.import_module("app.services.retrieval.faiss_store")
        module = importlib.reload(module)
        module.config.INDEX_DIR = index_dir
        module.config.EMBEDDING_MODEL = "test-embedding-model"

    return module, fake_faiss


class EmbeddingCacheTests(unittest.TestCase):
    def setUp(self):
        _FakeSentenceTransformer.instances.clear()
        self.addCleanup(sys.modules.pop, "app.services.retrieval.faiss_store", None)
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        Path(self.temp_dir.name, "faiss_meta.json").write_text(
            json.dumps([
                {
                    "id": "kb-1",
                    "question": "Can I wear HeartBug walking?",
                    "short_answer": "Yes.",
                }
            ]),
            encoding="utf-8",
        )

    def _new_store(self, *, max_entries=2048, ttl_s=3600):
        module, fake_faiss = _load_faiss_store_module(self.temp_dir.name)
        store = module.FaissStore(
            embedding_cache_max_entries=max_entries,
            embedding_cache_ttl_s=ttl_s,
        )
        return store, fake_faiss

    def test_same_normalized_query_calls_model_once(self):
        store, _ = self._new_store()

        first = store.embed_query("Can I wear HeartBug walking?")
        second = store.embed_query("  can   i wear heartbug WALKING?  ")

        self.assertEqual(first, second)
        self.assertEqual(len(_FakeSentenceTransformer.instances[0].calls), 1)
        self.assertEqual(
            _FakeSentenceTransformer.instances[0].calls[0][0],
            ["can i wear heartbug walking?"],
        )

    def test_different_query_calls_model_again(self):
        store, _ = self._new_store()

        store.embed_query("Can I wear HeartBug walking?")
        store.embed_query("Other question")

        self.assertEqual(len(_FakeSentenceTransformer.instances[0].calls), 2)

    def test_expired_entry_reembeds(self):
        store, _ = self._new_store(ttl_s=0)

        store.embed_query("Can I wear HeartBug walking?")
        store.embed_query("Can I wear HeartBug walking?")

        self.assertEqual(len(_FakeSentenceTransformer.instances[0].calls), 2)

    def test_lru_max_size_evicts_old_entries(self):
        store, _ = self._new_store(max_entries=1)

        store.embed_query("Can I wear HeartBug walking?")
        store.embed_query("Other question")
        store.embed_query("Can I wear HeartBug walking?")

        self.assertEqual(len(_FakeSentenceTransformer.instances[0].calls), 3)

    def test_search_uses_cached_embedding(self):
        store, fake_faiss = self._new_store()

        store.embed_query("Can I wear HeartBug walking?")
        results = store.search("Can I wear HeartBug walking?", k=1)

        self.assertEqual(len(_FakeSentenceTransformer.instances[0].calls), 1)
        self.assertEqual(results[0][0]["id"], "kb-1")
        self.assertEqual(len(fake_faiss.index.search_calls), 1)

    def test_kb_service_embed_query_delegates_to_shared_faiss_store(self):
        calls = []

        class FakeSharedFaissStore:
            meta = []

            def embed_query(self, query):
                calls.append(query)
                return [0.1, 0.2, 0.3]

        fake_faiss_store_module = types.SimpleNamespace(
            FaissStore=lambda: FakeSharedFaissStore()
        )
        fake_bm25_module = types.SimpleNamespace(BM25Store=lambda: object())
        fake_hybrid_module = types.SimpleNamespace(
            rrf_fuse=lambda dense_results, sparse_results, k: []
        )
        modules = {
            "faiss": types.SimpleNamespace(),
            "fastapi": types.SimpleNamespace(FastAPI=object),
            "pydantic": types.SimpleNamespace(BaseModel=object),
            "sentence_transformers": types.SimpleNamespace(SentenceTransformer=object),
            "app.services.retrieval.faiss_store": fake_faiss_store_module,
            "app.services.retrieval.bm25_store": fake_bm25_module,
            "app.services.retrieval.hybrid": fake_hybrid_module,
        }
        previous_kb_module = sys.modules.pop("app.services.kb_service_hybrid", None)
        try:
            with patch.dict(sys.modules, modules):
                kb_module = importlib.import_module("app.services.kb_service_hybrid")

            service = kb_module.KnowledgeBaseService()

            self.assertEqual(service.embed_query("hello"), [0.1, 0.2, 0.3])
            self.assertEqual(calls, ["hello"])
        finally:
            sys.modules.pop("app.services.kb_service_hybrid", None)
            if previous_kb_module is not None:
                sys.modules["app.services.kb_service_hybrid"] = previous_kb_module


if __name__ == "__main__":
    unittest.main()
