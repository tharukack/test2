import asyncio
import sys
import types
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import dotenv  # noqa: F401
except ModuleNotFoundError:
    sys.modules["dotenv"] = types.SimpleNamespace(load_dotenv=lambda: None)

try:
    import asyncpg  # noqa: F401
except ModuleNotFoundError:
    sys.modules["asyncpg"] = types.SimpleNamespace(Pool=object)

try:
    import httpx  # noqa: F401
except ModuleNotFoundError:
    sys.modules["httpx"] = types.SimpleNamespace(
        RequestError=Exception,
        HTTPStatusError=Exception,
    )

try:
    import openai  # noqa: F401
except ModuleNotFoundError:
    sys.modules["openai"] = types.SimpleNamespace(
        OpenAI=object,
        AsyncOpenAI=lambda api_key=None: object(),
    )

import app.services.semantic_response_cache_service as semantic_cache_module
import app.services.query_logger_service as query_logger_module
from app.services.local_llm_combiner_service import CachedAnswerForCombiner, LocalLlmCombinerService
from app.services.llm_service_open_ai import CachedAnswerForOpenAICombiner, LLMService
from app.services.query_logger_service import QueryLoggerService
from app.services.semantic_response_cache_service import SemanticResponseCacheService
from app.services.semantic_response_cache_service import SemanticCacheIndexEntry
from app.services.small_talk_cache_service import SmallTalkCacheEntry, SmallTalkCacheService
from app.types.output_llm_type import ClassificationItem, OpenAICleanResponse


def _embed_stub(query: str) -> list[float]:
    embedding = [0.0] * 1024
    normalized = (query or "").lower()
    if "shower" in normalized:
        embedding[0] = 1.0
    elif "travel" in normalized:
        embedding[1] = 1.0
    else:
        embedding[2] = 1.0
    return embedding


def _clean_response(
    *,
    normalized_text: list[str],
    classification: list[ClassificationItem],
    needs_web_search: bool = False,
) -> OpenAICleanResponse:
    has_symptom = any(
        item.intent == "INFORM_INTENT"
        and item.category == "SYMPTOM_INFORM"
        for item in classification
    )
    return OpenAICleanResponse(
        clean_text=normalized_text,
        normalized_text=normalized_text,
        classification=classification,
        is_small_talk=False,
        small_talk_response="",
        calming_response=(
            "Sorry you are not feeling well. Would you like me to start a manual recording?"
            if has_symptom
            else ""
        ),
        needs_web_search=needs_web_search,
        remindPeriod=None,
    )


class _FakeAcquire:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakePool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        return _FakeAcquire(self.conn)


class _FakeConn:
    def __init__(self, fetch_results: list[list[dict]], fetchrow_results: list[dict | None] | None = None):
        self.fetch_results = list(fetch_results)
        self.fetchrow_results = list(fetchrow_results or [])
        self.fetch_calls = []
        self.fetchrow_calls = []
        self.executed = []

    async def fetch(self, sql, *args):
        self.fetch_calls.append((sql, args))
        return self.fetch_results.pop(0)

    async def fetchrow(self, sql, *args):
        self.fetchrow_calls.append((sql, args))
        if self.fetchrow_results:
            return self.fetchrow_results.pop(0)
        return None

    async def execute(self, sql, *args):
        self.executed.append((sql, args))


def _cache_entry(
    *,
    cache_id: uuid.UUID,
    normalized_query: str,
    response_text: str,
    embedding: list[float],
    kb_item_ids: list[str],
    combinable_answer: str | None = None,
    intent: str = "QUESTION_INTENT",
    category: str = "COMPANY_KB_Q",
    subcategory: str = "GENERAL",
) -> SemanticCacheIndexEntry:
    return SemanticCacheIndexEntry(
        cache_id=cache_id,
        normalized_query=normalized_query,
        response_text=response_text,
        combinable_answer=combinable_answer if combinable_answer is not None else response_text,
        embedding=embedding,
        intent=intent,
        category=category,
        subcategory=subcategory,
        kb_item_ids=kb_item_ids,
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        active=True,
    )


class SemanticResponseCacheServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = SemanticResponseCacheService(_embed_stub)

    def test_company_kb_question_is_cacheable(self):
        llm_output = _clean_response(
            normalized_text=["Can I shower with HeartBug?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                )
            ],
        )

        candidate, reason = self.service.build_candidate(llm_output)

        self.assertEqual(reason, "cacheable")
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate.normalized_query, "can i shower with heartbug?")

    def test_web_search_is_not_cacheable(self):
        llm_output = _clean_response(
            normalized_text=["What is the weather today?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="GENERAL_Q",
                    subcategory="NON_MEDICAL",
                    confidence=0.95,
                )
            ],
            needs_web_search=True,
        )

        candidate, reason = self.service.build_candidate(llm_output)

        self.assertIsNone(candidate)
        self.assertEqual(reason, "web_search")

    def test_multi_intent_is_not_cacheable(self):
        llm_output = _clean_response(
            normalized_text=["Can I shower with HeartBug?", "Order stickers."],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                ),
                ClassificationItem(
                    intent="COMMAND_INTENT",
                    category="STICKER_ORDER_CMD",
                    subcategory="",
                    confidence=0.95,
                ),
            ],
        )

        candidate, reason = self.service.build_candidate(llm_output)

        self.assertIsNone(candidate)
        self.assertEqual(reason, "multi_or_empty_intent")

    def test_symptom_is_not_cacheable(self):
        llm_output = _clean_response(
            normalized_text=["I feel dizzy."],
            classification=[
                ClassificationItem(
                    intent="INFORM_INTENT",
                    category="SYMPTOM_INFORM",
                    subcategory="DIZZY",
                    confidence=0.95,
                )
            ],
        )

        candidate, reason = self.service.build_candidate(llm_output)

        self.assertIsNone(candidate)
        self.assertEqual(reason, "not_cacheable:INFORM_INTENT:SYMPTOM_INFORM:DIZZY")

    def test_multi_intent_all_kb_cacheable_builds_ordered_candidates(self):
        llm_output = _clean_response(
            normalized_text=["Can I shower with HeartBug?", "Can I travel with HeartBug?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                ),
                ClassificationItem(
                    intent="INFORM_INTENT",
                    category="KB_SEARCH_INFORM",
                    subcategory="GENERAL",
                    confidence=0.95,
                ),
            ],
        )

        candidates, reason = self.service.build_multi_candidates(llm_output)

        self.assertEqual(reason, "cacheable")
        self.assertEqual([item.normalized_query for item in candidates], [
            "can i shower with heartbug?",
            "can i travel with heartbug?",
        ])

    def test_multi_intent_mixed_classification_rejects_multi_cache(self):
        llm_output = _clean_response(
            normalized_text=["Can I shower with HeartBug?", "I feel dizzy."],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                ),
                ClassificationItem(
                    intent="INFORM_INTENT",
                    category="SYMPTOM_INFORM",
                    subcategory="DIZZY",
                    confidence=0.95,
                ),
            ],
        )

        candidates, reason = self.service.build_multi_candidates(llm_output)

        self.assertIsNone(candidates)
        self.assertEqual(reason, "not_cacheable:INFORM_INTENT:SYMPTOM_INFORM:DIZZY")

    def test_multi_intent_web_search_rejects_multi_cache(self):
        llm_output = _clean_response(
            normalized_text=["Can I shower with HeartBug?", "What is the weather today?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="GENERAL_Q",
                    subcategory="NON_MEDICAL",
                    confidence=0.95,
                ),
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="GENERAL_Q",
                    subcategory="NON_MEDICAL",
                    confidence=0.95,
                ),
            ],
            needs_web_search=True,
        )

        candidates, reason = self.service.build_multi_candidates(llm_output)

        self.assertIsNone(candidates)
        self.assertEqual(reason, "web_search")


class SemanticResponseCacheLookupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.service = SemanticResponseCacheService(_embed_stub)
        self.original_get_pool = semantic_cache_module.get_pool

    def tearDown(self):
        semantic_cache_module.get_pool = self.original_get_pool

    async def test_multi_lookup_all_hits_returns_ordered_hits(self):
        first_cache_id = uuid.uuid4()
        second_cache_id = uuid.uuid4()
        self.service._swap_index([
            _cache_entry(
                cache_id=first_cache_id,
                normalized_query="can i shower with heartbug?",
                response_text="You can shower after the setup instructions.",
                embedding=_embed_stub("shower"),
                kb_item_ids=["kb-1"],
            ),
            _cache_entry(
                cache_id=second_cache_id,
                normalized_query="can i travel with heartbug?",
                response_text="You can travel with HeartBug.",
                embedding=_embed_stub("travel"),
                kb_item_ids=["kb-2"],
            ),
        ])
        conn = _FakeConn([])
        pool = _FakePool(conn)

        async def fake_get_pool():
            return pool

        semantic_cache_module.get_pool = fake_get_pool
        llm_output = _clean_response(
            normalized_text=["Can I shower with HeartBug?", "Can I travel with HeartBug?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                ),
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                ),
            ],
        )

        result, candidates, status = await self.service.lookup_many(llm_output)

        self.assertEqual(status, "hit")
        self.assertIsNotNone(result)
        self.assertEqual(result.cache_ids, [first_cache_id, second_cache_id])
        self.assertEqual(result.kb_item_ids, ["kb-1", "kb-2"])
        self.assertEqual(result.min_score, 1.0)
        self.assertEqual(len(candidates), 2)
        self.assertEqual(len(conn.executed), 1)

    async def test_multi_lookup_partial_hit_falls_back_without_marking_hits(self):
        self.service._swap_index([
            _cache_entry(
                cache_id=uuid.uuid4(),
                normalized_query="can i shower with heartbug?",
                response_text="You can shower after setup.",
                embedding=_embed_stub("shower"),
                kb_item_ids=["kb-1"],
            ),
        ])
        conn = _FakeConn([])
        pool = _FakePool(conn)

        async def fake_get_pool():
            return pool

        semantic_cache_module.get_pool = fake_get_pool
        llm_output = _clean_response(
            normalized_text=["Can I shower with HeartBug?", "Can I travel with HeartBug?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                ),
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                ),
            ],
        )

        result, candidates, status = await self.service.lookup_many(llm_output)

        self.assertIsNone(result)
        self.assertEqual(status, "partial_or_miss")
        self.assertGreaterEqual(len(candidates), 1)
        self.assertEqual(conn.executed, [])

    async def test_single_lookup_faiss_hit_marks_db_without_fetching(self):
        cache_id = uuid.uuid4()
        self.service._swap_index([
            _cache_entry(
                cache_id=cache_id,
                normalized_query="can i shower with heartbug?",
                response_text="You can shower with HeartBug.",
                embedding=_embed_stub("shower"),
                kb_item_ids=["kb-1"],
            ),
        ])
        conn = _FakeConn([])
        pool = _FakePool(conn)

        async def fake_get_pool():
            return pool

        semantic_cache_module.get_pool = fake_get_pool
        llm_output = _clean_response(
            normalized_text=["Can I shower with HeartBug?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                ),
            ],
        )

        result, candidate, status = await self.service.lookup(llm_output)

        self.assertEqual(status, "hit")
        self.assertEqual(result.cache_id, cache_id)
        self.assertEqual(candidate.normalized_query, "can i shower with heartbug?")
        self.assertEqual(conn.fetchrow_calls, [])
        self.assertEqual(conn.fetch_calls, [])
        self.assertEqual(len(conn.executed), 1)

    async def test_faiss_hit_with_wrong_category_is_rejected(self):
        self.service._swap_index([
            _cache_entry(
                cache_id=uuid.uuid4(),
                normalized_query="can i shower with heartbug?",
                response_text="Wrong category response.",
                embedding=_embed_stub("shower"),
                kb_item_ids=["kb-1"],
                category="OTHER_CATEGORY",
            ),
        ])
        conn = _FakeConn([])
        pool = _FakePool(conn)

        async def fake_get_pool():
            return pool

        semantic_cache_module.get_pool = fake_get_pool
        llm_output = _clean_response(
            normalized_text=["Can I shower with HeartBug?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                ),
            ],
        )

        result, _candidate, status = await self.service.lookup(llm_output)

        self.assertIsNone(result)
        self.assertEqual(status, "miss")
        self.assertEqual(conn.executed, [])

    async def test_reload_faiss_index_loads_active_rows_from_postgres(self):
        cache_id = uuid.uuid4()
        conn = _FakeConn([
            [{
                "cache_id": cache_id,
                "normalized_query": "can i shower with heartbug?",
                "final_response_text": "You can shower with HeartBug.",
                "combinable_answer": "You can shower with HeartBug.",
                "embedding_text": "[" + ",".join(str(value) for value in _embed_stub("shower")) + "]",
                "intent": "QUESTION_INTENT",
                "category": "COMPANY_KB_Q",
                "subcategory": "GENERAL",
                "kb_item_ids": ["kb-1"],
                "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
                "active": True,
            }]
        ])
        pool = _FakePool(conn)

        async def fake_get_pool():
            return pool

        semantic_cache_module.get_pool = fake_get_pool

        await self.service.reload_faiss_index()

        self.assertEqual(self.service._index_size(), 1)

    async def test_save_updates_postgres_and_faiss_index(self):
        cache_id = uuid.uuid4()
        conn = _FakeConn([], fetchrow_results=[{"cache_id": cache_id}])
        pool = _FakePool(conn)

        async def fake_get_pool():
            return pool

        semantic_cache_module.get_pool = fake_get_pool
        classification = ClassificationItem(
            intent="QUESTION_INTENT",
            category="COMPANY_KB_Q",
            subcategory="GENERAL",
            confidence=0.95,
        )
        candidate = self.service._candidate_without_embedding(
            "can i shower with heartbug?",
            classification,
        )

        saved_id = await self.service.save(
            candidate,
            "You can shower with HeartBug.",
            combinable_answer="You can shower with HeartBug.",
            kb_item_ids=["kb-1"],
        )

        self.assertEqual(saved_id, cache_id)
        self.assertEqual(len(conn.fetchrow_calls), 1)
        self.assertEqual(conn.fetchrow_calls[0][1][4], "You can shower with HeartBug.")
        self.assertEqual(self.service._index_size(), 1)

    async def test_deterministic_multi_combine_returns_ordered_answer(self):
        first_cache_id = uuid.uuid4()
        second_cache_id = uuid.uuid4()
        self.service._swap_index([
            _cache_entry(
                cache_id=first_cache_id,
                normalized_query="can i shower with heartbug?",
                response_text="Good question! You can shower with HeartBug. Let me know if you need anything.",
                combinable_answer="You can shower with HeartBug.",
                embedding=_embed_stub("shower"),
                kb_item_ids=["kb-1"],
            ),
            _cache_entry(
                cache_id=second_cache_id,
                normalized_query="can i travel with heartbug?",
                response_text="You can travel with HeartBug. Let me know if you need anything.",
                combinable_answer="You can travel with HeartBug.",
                embedding=_embed_stub("travel"),
                kb_item_ids=["kb-2"],
            ),
        ])
        conn = _FakeConn([])
        pool = _FakePool(conn)

        async def fake_get_pool():
            return pool

        semantic_cache_module.get_pool = fake_get_pool
        llm_output = _clean_response(
            normalized_text=["Can I shower with HeartBug?", "Can I travel with HeartBug?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                ),
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="COMPANY_KB_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                ),
            ],
        )

        result, _candidates, status = await self.service.lookup_many(llm_output, mark_hits=False)
        combined, combine_status, selected_count, skipped_count = self.service.combine_many_deterministically(result)

        self.assertEqual(status, "hit")
        self.assertEqual(combine_status, "combined")
        self.assertEqual(selected_count, 2)
        self.assertEqual(skipped_count, 0)
        self.assertTrue(combined.startswith("You can shower with HeartBug. You can travel with HeartBug."))
        self.assertNotIn("Good question", combined)

    async def test_deterministic_multi_combine_rejects_missing_combinable_answer(self):
        result = semantic_cache_module.MultiSemanticCacheLookupResult(
            hits=[
                semantic_cache_module.SemanticCacheLookupResult(
                    cache_id=uuid.uuid4(),
                    response_text="You can shower with HeartBug.",
                    combinable_answer="You can shower with HeartBug.",
                    score=1.0,
                    kb_item_ids=[],
                    candidate=self.service._candidate_without_embedding(
                        "can i shower with heartbug?",
                        ClassificationItem(
                            intent="QUESTION_INTENT",
                            category="COMPANY_KB_Q",
                            subcategory="GENERAL",
                            confidence=0.95,
                        ),
                    ),
                ),
                semantic_cache_module.SemanticCacheLookupResult(
                    cache_id=uuid.uuid4(),
                    response_text="You can travel with HeartBug.",
                    combinable_answer=None,
                    score=1.0,
                    kb_item_ids=[],
                    candidate=self.service._candidate_without_embedding(
                        "can i travel with heartbug?",
                        ClassificationItem(
                            intent="QUESTION_INTENT",
                            category="COMPANY_KB_Q",
                            subcategory="GENERAL",
                            confidence=0.95,
                        ),
                    ),
                ),
            ],
            min_score=1.0,
            cache_ids=[],
            kb_item_ids=[],
        )

        combined, status, selected_count, skipped_count = self.service.combine_many_deterministically(result)

        self.assertIsNone(combined)
        self.assertEqual(status, "missing_combinable_answer")
        self.assertEqual(selected_count, 0)
        self.assertEqual(skipped_count, 0)

    async def test_deterministic_multi_combine_dedupes_similar_answers(self):
        classification = ClassificationItem(
            intent="QUESTION_INTENT",
            category="COMPANY_KB_Q",
            subcategory="GENERAL",
            confidence=0.95,
        )
        result = semantic_cache_module.MultiSemanticCacheLookupResult(
            hits=[
                semantic_cache_module.SemanticCacheLookupResult(
                    cache_id=uuid.uuid4(),
                    response_text="You can shower with HeartBug.",
                    combinable_answer="You can shower with HeartBug.",
                    score=1.0,
                    kb_item_ids=[],
                    candidate=semantic_cache_module.SemanticCacheCandidate(
                        normalized_query="can i shower with heartbug?",
                        classification=classification,
                        embedding=_embed_stub("shower"),
                    ),
                ),
                semantic_cache_module.SemanticCacheLookupResult(
                    cache_id=uuid.uuid4(),
                    response_text="You can wear HeartBug in the shower.",
                    combinable_answer="You can wear HeartBug in the shower.",
                    score=1.0,
                    kb_item_ids=[],
                    candidate=semantic_cache_module.SemanticCacheCandidate(
                        normalized_query="can i wear heartbug in the shower?",
                        classification=classification,
                        embedding=_embed_stub("shower"),
                    ),
                ),
            ],
            min_score=1.0,
            cache_ids=[],
            kb_item_ids=[],
        )

        combined, status, selected_count, skipped_count = self.service.combine_many_deterministically(result)

        self.assertIsNone(combined)
        self.assertEqual(status, "not_enough_distinct_answers")
        self.assertEqual(selected_count, 1)
        self.assertEqual(skipped_count, 1)


class LocalLlmCombinerServiceTests(unittest.IsolatedAsyncioTestCase):
    def _answers(self):
        return [
            CachedAnswerForCombiner(
                query="can i shower with heartbug?",
                response_text="You can shower after the setup instructions.",
                cache_id=str(uuid.uuid4()),
                score=0.96,
            ),
            CachedAnswerForCombiner(
                query="can i travel with heartbug?",
                response_text="You can travel with HeartBug.",
                cache_id=str(uuid.uuid4()),
                score=0.94,
            ),
        ]

    async def test_combiner_returns_response(self):
        async def post_json(payload):
            self.assertEqual(payload["model"], "unsloth/Qwen3.5-2B-GGUF:UD-Q4_K_XL")
            self.assertEqual(payload["chat_template_kwargs"], {"enable_thinking": False})
            self.assertTrue(payload["messages"][0]["content"].startswith("/no_think"))
            self.assertTrue(payload["messages"][1]["content"].startswith("/no_think"))
            return {
                "choices": [
                    {"message": {"content": "You can shower after setup, and you can travel with HeartBug."}}
                ]
            }

        service = LocalLlmCombinerService(post_json=post_json)

        response, status = await service.combine_cached_answers(
            raw_text="Can I shower and travel with HeartBug?",
            cached_answers=self._answers(),
        )

        self.assertEqual(status, "combined")
        self.assertIn("travel", response)

    async def test_combiner_fallback_token_falls_back(self):
        async def post_json(_payload):
            return {"choices": [{"message": {"content": "FALLBACK_OPENAI"}}]}

        service = LocalLlmCombinerService(post_json=post_json)

        response, status = await service.combine_cached_answers("question", self._answers())

        self.assertIsNone(response)
        self.assertEqual(status, "model_fallback")

    async def test_combiner_empty_output_falls_back(self):
        async def post_json(_payload):
            return {"choices": [{"message": {"content": "   "}}]}

        service = LocalLlmCombinerService(post_json=post_json)

        response, status = await service.combine_cached_answers("question", self._answers())

        self.assertIsNone(response)
        self.assertEqual(status, "empty_response")

    async def test_combiner_overlong_output_falls_back(self):
        async def post_json(_payload):
            return {"choices": [{"message": {"content": "x" * 2000}}]}

        service = LocalLlmCombinerService(post_json=post_json)

        response, status = await service.combine_cached_answers("question", self._answers())

        self.assertIsNone(response)
        self.assertEqual(status, "overlong_response")


class _FakeOpenAICompletions:
    def __init__(self, content: str):
        self.content = content
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return types.SimpleNamespace(
            choices=[
                types.SimpleNamespace(
                    message=types.SimpleNamespace(content=self.content)
                )
            ]
        )


class _FakeOpenAIClient:
    def __init__(self, completions: _FakeOpenAICompletions):
        self.chat = types.SimpleNamespace(completions=completions)


class OpenAICacheCombinerTests(unittest.IsolatedAsyncioTestCase):
    def _answers(self):
        return [
            CachedAnswerForOpenAICombiner(
                query="can i shower with heartbug?",
                response_text="You can shower after the setup instructions.",
                cache_id=str(uuid.uuid4()),
                score=0.96,
            ),
            CachedAnswerForOpenAICombiner(
                query="can i travel with heartbug?",
                response_text="You can travel with HeartBug.",
                cache_id=str(uuid.uuid4()),
                score=0.94,
            ),
        ]

    async def test_openai_combiner_uses_small_cache_prompt(self):
        completions = _FakeOpenAICompletions(
            "You can shower after setup, and you can travel with HeartBug."
        )
        service = LLMService(model="test-model", client=_FakeOpenAIClient(completions))

        response, status = await service.combine_cached_answers(
            raw_text="Can I shower and travel with HeartBug?",
            cached_answers=self._answers(),
        )

        self.assertEqual(status, "combined")
        self.assertIn("travel", response)
        self.assertEqual(len(completions.calls), 1)
        call = completions.calls[0]
        self.assertEqual(call["model"], "test-model")
        self.assertEqual(len(call["messages"]), 2)
        self.assertIn("Use only the supplied answers", call["messages"][0]["content"])
        self.assertIn("Approved answers", call["messages"][1]["content"])

    async def test_openai_combiner_fallback_token_falls_back(self):
        completions = _FakeOpenAICompletions("FALLBACK_OPENAI")
        service = LLMService(model="test-model", client=_FakeOpenAIClient(completions))

        response, status = await service.combine_cached_answers(
            raw_text="question",
            cached_answers=self._answers(),
        )

        self.assertIsNone(response)
        self.assertEqual(status, "model_fallback")

    async def test_generate_combinable_answer_uses_dedicated_prompt(self):
        completions = _FakeOpenAICompletions("You can shower with HeartBug.")
        service = LLMService(model="test-model", client=_FakeOpenAIClient(completions))

        response, status = await service.generate_combinable_answer(
            "Good question! You can shower with HeartBug. Let me know if you need anything."
        )

        self.assertEqual(status, "generated")
        self.assertEqual(response, "You can shower with HeartBug.")
        call = completions.calls[0]
        self.assertEqual(call["temperature"], 0.0)
        self.assertIn("reusable answer body", call["messages"][0]["content"])


class QueryLoggerSemanticCacheMetadataTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.original_get_pool = query_logger_module.get_pool

    def tearDown(self):
        query_logger_module.get_pool = self.original_get_pool

    async def test_finish_turn_writes_multi_cache_metadata(self):
        conn = _FakeConn([])
        pool = _FakePool(conn)
        cache_ids = [uuid.uuid4(), uuid.uuid4()]

        async def fake_get_pool():
            return pool

        query_logger_module.get_pool = fake_get_pool
        logger = QueryLoggerService()

        await logger.finish_turn(
            turn_id=uuid.uuid4(),
            llm_response="Combined response.",
            kb_item_ids=["kb-1", "kb-2"],
            semantic_cache_hit=True,
            semantic_cache_score=0.94,
            semantic_cache_mode="multi_combined",
            semantic_cache_ids=cache_ids,
            semantic_cache_combiner_model="local-llm-test-model",
            response_source="semantic_cache_multi_deterministic_combined",
        )

        self.assertEqual(len(conn.executed), 1)
        args = conn.executed[0][1]
        self.assertTrue(args[4])
        self.assertEqual(args[7], "multi_combined")
        self.assertEqual(args[8], [str(cache_id) for cache_id in cache_ids])
        self.assertEqual(args[9], "local-llm-test-model")
        self.assertEqual(args[13], "semantic_cache_multi_deterministic_combined")


class SmallTalkCacheServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = SmallTalkCacheService(_embed_stub)

    def _entry(
        self,
        normalized_query: str,
        *,
        response_text: str = "Cached small talk.",
        small_talk_type: str = "greeting",
        cache_id: uuid.UUID | None = None,
        persisted: bool = True,
        expires_at: datetime | None = None,
    ) -> SmallTalkCacheEntry:
        return SmallTalkCacheEntry(
            cache_id=cache_id if persisted else None,
            query_text=normalized_query,
            normalized_query=normalized_query,
            query_hash=self.service._query_hash(normalized_query, small_talk_type),
            response_text=response_text,
            small_talk_type=small_talk_type,
            classification=ClassificationItem(
                intent="QUESTION_INTENT",
                category="SMALL_TALK_Q",
                subcategory="GENERAL",
                confidence=0.95,
            ),
            embedding=_embed_stub(normalized_query),
            expires_at=expires_at or (datetime.now(timezone.utc) + timedelta(days=1)),
            persisted=persisted,
        )

    def test_short_greeting_is_safe_for_lookup(self):
        safe, status = self.service.is_safe_lookup_text("hello bugsy")

        self.assertTrue(safe)
        self.assertEqual(status, "greeting")

    def test_small_talk_exact_lookup_uses_memory(self):
        cache_id = uuid.uuid4()
        asyncio.run(self.service.upsert_entries([
            self._entry("hello bugsy", response_text="Hello.", cache_id=cache_id)
        ]))

        result, status = asyncio.run(self.service.lookup("hello bugsy"))

        self.assertEqual(status, "exact_hit")
        self.assertEqual(result.cache_id, cache_id)
        self.assertEqual(result.response_text, "Hello.")

    def test_small_talk_fuzzy_lookup_uses_memory(self):
        cache_id = uuid.uuid4()
        asyncio.run(self.service.upsert_entries([
            self._entry("hello bugsy", response_text="Hello.", cache_id=cache_id)
        ]))

        result, status = asyncio.run(self.service.lookup("hello bugs"))

        self.assertEqual(status, "fuzzy_hit")
        self.assertEqual(result.cache_id, cache_id)

    def test_small_talk_semantic_lookup_is_filtered_by_type(self):
        asyncio.run(self.service.upsert_entries([
            self._entry("hello", response_text="Wrong type.", small_talk_type="greeting", cache_id=uuid.uuid4()),
            self._entry("how are you", response_text="I'm doing well.", small_talk_type="casual", cache_id=uuid.uuid4()),
        ]))

        result, status = asyncio.run(self.service.lookup("are you with me"))

        self.assertEqual(status, "semantic_hit")
        self.assertEqual(result.response_text, "I'm doing well.")

    def test_small_talk_expired_entry_is_ignored(self):
        asyncio.run(self.service.upsert_entries([
            self._entry("hello", response_text="Hello.", small_talk_type="greeting", cache_id=uuid.uuid4()),
            self._entry(
                "how are you",
                response_text="Expired.",
                small_talk_type="casual",
                cache_id=uuid.uuid4(),
                expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
            ),
        ]))

        result, status = asyncio.run(self.service.lookup("how are you"))

        self.assertIsNone(result)
        self.assertEqual(status, "miss")

    def test_small_talk_pending_entry_returns_no_cache_id(self):
        asyncio.run(self.service.upsert_entries([
            self._entry("hello bugsy", response_text="Hello.", persisted=False)
        ]))

        result, status = asyncio.run(self.service.lookup("hello bugsy"))

        self.assertEqual(status, "exact_hit")
        self.assertIsNone(result.cache_id)
        self.assertEqual(result.response_text, "Hello.")

    def test_hearing_check_is_safe_for_lookup(self):
        safe, status = self.service.is_safe_lookup_text("Uh, can you hear me?")

        self.assertTrue(safe)
        self.assertEqual(status, "greeting")

    def test_presence_check_is_safe_for_lookup(self):
        safe, status = self.service.is_safe_lookup_text("Are you still there?")

        self.assertTrue(safe)
        self.assertEqual(status, "casual")

    def test_listening_check_is_safe_for_lookup(self):
        safe, status = self.service.is_safe_lookup_text("Can you understand me?")

        self.assertTrue(safe)
        self.assertEqual(status, "casual")

    def test_symptom_message_is_blocked_before_lookup(self):
        safe, status = self.service.is_safe_lookup_text("hi I feel dizzy")

        self.assertFalse(safe)
        self.assertEqual(status, "blocked_keyword")

    def test_unknown_short_text_does_not_use_small_talk_cache(self):
        safe, status = self.service.is_safe_lookup_text("can you")

        self.assertFalse(safe)
        self.assertEqual(status, "unknown_small_talk_type")

    def test_repeated_words_are_cleaned_before_lookup(self):
        cleaned = self.service.clean_lookup_text("Hey hey hey, how are you?")

        self.assertEqual(cleaned, "hey how are you")

    def test_filler_words_are_cleaned_before_lookup(self):
        cleaned = self.service.clean_lookup_text("Um uh mmm hey, how are you?")

        self.assertEqual(cleaned, "hey how are you")

    def test_only_filler_words_are_not_safe_for_lookup(self):
        safe, status = self.service.is_safe_lookup_text("um uh mmm")

        self.assertFalse(safe)
        self.assertEqual(status, "empty")

    def test_repeated_phrase_is_cleaned_before_lookup(self):
        cleaned = self.service.clean_lookup_text("How are you? How are you?")

        self.assertEqual(cleaned, "how are you")

    def test_repeated_safe_text_can_use_small_talk_cache(self):
        safe, status = self.service.is_safe_lookup_text("Hey hey hey, how are you?")

        self.assertTrue(safe)
        self.assertEqual(status, "casual")

    def test_repeated_blocked_text_is_still_blocked(self):
        safe, status = self.service.is_safe_lookup_text("Hi dizzy dizzy dizzy")

        self.assertFalse(safe)
        self.assertEqual(status, "blocked_keyword")

    def test_all_right_acknowledgement_is_not_safe_after_cleanup(self):
        cleaned = self.service.clean_lookup_text("No, no, no, no, I say that's all right.")
        safe, status = self.service.is_safe_lookup_text("No, no, no, no, I say that's all right.")

        self.assertEqual(cleaned, "no i say that's all right")
        self.assertFalse(safe)
        self.assertEqual(status, "unknown_small_talk_type")

    def test_agreement_text_does_not_use_small_talk_cache(self):
        safe, status = self.service.is_safe_lookup_text("Okay.")

        self.assertFalse(safe)
        self.assertEqual(status, "agreement_disagreement")

    def test_disagreement_text_does_not_use_small_talk_cache(self):
        safe, status = self.service.is_safe_lookup_text("No thanks.")

        self.assertFalse(safe)
        self.assertEqual(status, "agreement_disagreement")

    def test_no_worries_does_not_use_small_talk_cache(self):
        safe, status = self.service.is_safe_lookup_text("No worries.")

        self.assertFalse(safe)
        self.assertEqual(status, "agreement_disagreement")

    def test_pure_question_small_talk_is_save_eligible(self):
        llm_output = _clean_response(
            normalized_text=["Hello."],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="SMALL_TALK_Q",
                    subcategory="GENERAL",
                    confidence=0.95,
                )
            ],
        )
        llm_output.is_small_talk = True
        llm_output.small_talk_response = "Hi, how can I help?"

        eligible, item = self.service.is_pure_small_talk(llm_output)

        self.assertTrue(eligible)
        self.assertEqual(item.category, "SMALL_TALK_Q")

    def test_all_small_talk_classifications_are_save_eligible(self):
        llm_output = _clean_response(
            normalized_text=["How are you?", "How's it going?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="SMALL_TALK_Q",
                    subcategory="GENERAL",
                    confidence=1.0,
                ),
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="SMALL_TALK_Q",
                    subcategory="GENERAL",
                    confidence=1.0,
                ),
            ],
        )
        llm_output.is_small_talk = True
        llm_output.small_talk_response = "I'm good, thanks for asking."

        eligible, item = self.service.is_pure_small_talk(llm_output)

        self.assertTrue(eligible)
        self.assertEqual(item.category, "SMALL_TALK_Q")

    def test_mixed_small_talk_classifications_are_not_save_eligible(self):
        llm_output = _clean_response(
            normalized_text=["Hello.", "I feel dizzy."],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="SMALL_TALK_Q",
                    subcategory="GENERAL",
                    confidence=1.0,
                ),
                ClassificationItem(
                    intent="INFORM_INTENT",
                    category="SYMPTOM_INFORM",
                    subcategory="DIZZY",
                    confidence=1.0,
                ),
            ],
        )
        llm_output.is_small_talk = True
        llm_output.small_talk_response = "Hi."

        eligible, item = self.service.is_pure_small_talk(llm_output)

        self.assertFalse(eligible)
        self.assertIsNone(item)

    def test_hows_it_going_is_safe_for_lookup(self):
        safe, status = self.service.is_safe_lookup_text("How's it going?")

        self.assertTrue(safe)
        self.assertEqual(status, "casual")

    def test_patient_profile_small_talk_is_not_save_eligible(self):
        llm_output = _clean_response(
            normalized_text=["What is my name?"],
            classification=[
                ClassificationItem(
                    intent="QUESTION_INTENT",
                    category="SMALL_TALK_Q",
                    subcategory="PATIENT_PROFILE",
                    confidence=0.95,
                )
            ],
        )
        llm_output.is_small_talk = True
        llm_output.small_talk_response = "Your name is Sam."

        eligible, item = self.service.is_pure_small_talk(llm_output)

        self.assertFalse(eligible)
        self.assertIsNone(item)


if __name__ == "__main__":
    unittest.main()
