import asyncio
import sys
import types
import unittest
import uuid
import json
from datetime import datetime, timezone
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

from app.services.db_write_event_service import (  # noqa: E402
    DB_WRITE_STREAM_KEY,
    EVENT_OPENAI_TOKEN_USAGE,
    EVENT_SEMANTIC_CACHE_SAVE,
    EVENT_SMALL_TALK_CACHE_HITS,
    EVENT_SMALL_TALK_CACHE_SAVE,
    EVENT_TURN_CLEANED,
    EVENT_TURN_FINISHED,
    DbWriteEventPublisher,
)
from app.services.semantic_response_cache_service import SemanticCacheCandidate  # noqa: E402
from app.services.small_talk_cache_service import SmallTalkCacheEntry  # noqa: E402
from app.types.output_llm_type import ClassificationItem  # noqa: E402


class _FakeRedis:
    def __init__(self, *, fail: bool = False):
        self.fail = fail
        self.xadd_calls = []

    async def xadd(self, stream, fields):
        if self.fail:
            raise RuntimeError("redis unavailable")
        self.xadd_calls.append((stream, fields))
        return "1-0"


class _FakeLoggerDb:
    def __init__(self):
        self.saved_cleaning = []
        self.finished_turns = []
        self.updated_openai_usage = []

    def build_norm_pairs(self, normalized_list):
        return [(uuid.uuid4(), text) for text in normalized_list]

    async def save_cleaning_and_classification(self, **kwargs):
        self.saved_cleaning.append(kwargs)

    async def finish_turn(self, **kwargs):
        self.finished_turns.append(kwargs)

    async def update_openai_token_usage(self, **kwargs):
        self.updated_openai_usage.append(kwargs)


class _FakeSpan:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _FakeTrace:
    enabled = True

    def __init__(self):
        self.metadata = {
            "openai_prompt_tokens": 100,
            "openai_completion_tokens": 25,
            "openai_total_tokens": 125,
            "openai_cached_prompt_tokens": 64,
            "openai_uncached_prompt_tokens": 36,
            "openai_reasoning_tokens": 3,
            "openai_token_usage": [
                {
                    "phase": "openai_general_request",
                    "model": "gpt-test",
                    "prompt_cache_key": "bugsy-response-v1",
                    "prompt_tokens": 100,
                    "completion_tokens": 25,
                    "total_tokens": 125,
                    "cached_prompt_tokens": 64,
                    "uncached_prompt_tokens": 36,
                    "reasoning_tokens": 3,
                    "accepted_prediction_tokens": 0,
                    "rejected_prediction_tokens": 0,
                }
            ],
        }

    def span(self, *args, **kwargs):
        return _FakeSpan()


class DbWriteEventPublisherTests(unittest.IsolatedAsyncioTestCase):
    async def test_save_cleaning_enqueues_event(self):
        logger_db = _FakeLoggerDb()
        redis = _FakeRedis()
        publisher = DbWriteEventPublisher(logger_db)
        publisher.set_client(redis)

        norm_pairs = await publisher.save_cleaning_and_classification(
            turn_id=uuid.uuid4(),
            cleaned_list=["Can I wear it swimming?"],
            normalized_list=["can i wear heartbug swimming?"],
            is_small_talk=False,
            needs_web_search=False,
            calming_response="",
            small_talk_response="",
            classification=[{"intent": "QUESTION_INTENT"}],
            clean_retry=True,
            clean_repaired=True,
            clean_reask=False,
        )

        await publisher.drain_background_tasks()

        self.assertEqual(len(norm_pairs), 1)
        self.assertEqual(len(redis.xadd_calls), 1)
        stream, fields = redis.xadd_calls[0]
        self.assertEqual(stream, DB_WRITE_STREAM_KEY)
        self.assertEqual(fields["event_type"], EVENT_TURN_CLEANED)
        payload = json.loads(fields["payload"])["payload"]
        self.assertTrue(payload["clean_retry"])
        self.assertTrue(payload["clean_repaired"])
        self.assertFalse(payload["clean_reask"])
        self.assertEqual(logger_db.saved_cleaning, [])

    async def test_save_cleaning_falls_back_when_redis_enqueue_fails(self):
        logger_db = _FakeLoggerDb()
        redis = _FakeRedis(fail=True)
        publisher = DbWriteEventPublisher(logger_db)
        publisher.set_client(redis)

        await publisher.save_cleaning_and_classification(
            turn_id=uuid.uuid4(),
            cleaned_list=["Can I wear it swimming?"],
            normalized_list=["can i wear heartbug swimming?"],
            is_small_talk=False,
            needs_web_search=False,
            calming_response="",
            small_talk_response="",
            classification=[],
            clean_reask=True,
        )

        with self.assertLogs("app.services.db_write_event_service", level="ERROR"):
            await publisher.drain_background_tasks()

        self.assertEqual(len(logger_db.saved_cleaning), 1)
        self.assertEqual(
            logger_db.saved_cleaning[0]["normalized_list"],
            ["can i wear heartbug swimming?"],
        )
        self.assertTrue(logger_db.saved_cleaning[0]["clean_reask"])

    async def test_save_cleaning_returns_norm_pairs_before_background_enqueue_finishes(self):
        class BlockingRedis(_FakeRedis):
            def __init__(self):
                super().__init__()
                self.started = asyncio.Event()
                self.release = asyncio.Event()

            async def xadd(self, stream, fields):
                self.started.set()
                await self.release.wait()
                return await super().xadd(stream, fields)

        logger_db = _FakeLoggerDb()
        redis = BlockingRedis()
        publisher = DbWriteEventPublisher(logger_db)
        publisher.set_client(redis)

        norm_pairs = await publisher.save_cleaning_and_classification(
            turn_id=uuid.uuid4(),
            cleaned_list=["Can I wear it swimming?"],
            normalized_list=["can i wear heartbug swimming?"],
            is_small_talk=False,
            needs_web_search=False,
            calming_response="",
            small_talk_response="",
            classification=[],
        )

        self.assertEqual(len(norm_pairs), 1)
        self.assertEqual(redis.xadd_calls, [])

        await redis.started.wait()
        redis.release.set()
        await publisher.drain_background_tasks()

        self.assertEqual(len(redis.xadd_calls), 1)

    async def test_save_semantic_cache_enqueues_combinable_answer(self):
        logger_db = _FakeLoggerDb()
        redis = _FakeRedis()
        publisher = DbWriteEventPublisher(logger_db)
        publisher.set_client(redis)
        candidate = SemanticCacheCandidate(
            normalized_query="can i shower with heartbug?",
            classification=ClassificationItem(
                intent="QUESTION_INTENT",
                category="COMPANY_KB_Q",
                subcategory="GENERAL",
                confidence=0.95,
            ),
            embedding=[1.0] + [0.0] * 1023,
        )

        await publisher.save_semantic_cache(
            candidate=candidate,
            response_text="Good question! You can shower with HeartBug.",
            combinable_answer="You can shower with HeartBug.",
            kb_item_ids=["kb-1"],
        )

        self.assertEqual(len(redis.xadd_calls), 1)
        stream, fields = redis.xadd_calls[0]
        self.assertEqual(stream, DB_WRITE_STREAM_KEY)
        self.assertEqual(fields["event_type"], EVENT_SEMANTIC_CACHE_SAVE)
        payload = json.loads(fields["payload"])["payload"]
        self.assertEqual(payload["combinable_answer"], "You can shower with HeartBug.")

    async def test_finish_turn_enqueues_response_source(self):
        logger_db = _FakeLoggerDb()
        redis = _FakeRedis()
        publisher = DbWriteEventPublisher(logger_db)
        publisher.set_client(redis)

        await publisher.finish_turn(
            turn_id=uuid.uuid4(),
            llm_response="Cached answer.",
            response_source="semantic_cache_single",
            semantic_cache_hit=True,
        )

        self.assertEqual(len(redis.xadd_calls), 1)
        stream, fields = redis.xadd_calls[0]
        self.assertEqual(stream, DB_WRITE_STREAM_KEY)
        self.assertEqual(fields["event_type"], EVENT_TURN_FINISHED)
        payload = json.loads(fields["payload"])["payload"]
        self.assertEqual(payload["response_source"], "semantic_cache_single")

    async def test_finish_turn_enqueues_openai_usage_from_trace(self):
        logger_db = _FakeLoggerDb()
        redis = _FakeRedis()
        publisher = DbWriteEventPublisher(logger_db)
        publisher.set_client(redis)

        await publisher.finish_turn(
            turn_id=uuid.uuid4(),
            llm_response="Done.",
            response_source="general_llm",
            perf_trace=_FakeTrace(),
        )

        self.assertEqual(len(redis.xadd_calls), 1)
        _, fields = redis.xadd_calls[0]
        payload = json.loads(fields["payload"])["payload"]
        self.assertEqual(payload["openai_prompt_tokens"], 100)
        self.assertEqual(payload["openai_completion_tokens"], 25)
        self.assertEqual(payload["openai_cached_prompt_tokens"], 64)
        self.assertEqual(payload["openai_token_usage"][0]["prompt_cache_key"], "bugsy-response-v1")

    async def test_update_openai_token_usage_enqueues_event(self):
        logger_db = _FakeLoggerDb()
        redis = _FakeRedis()
        publisher = DbWriteEventPublisher(logger_db)
        publisher.set_client(redis)

        await publisher.update_openai_token_usage(turn_id=uuid.uuid4(), perf_trace=_FakeTrace())

        self.assertEqual(len(redis.xadd_calls), 1)
        stream, fields = redis.xadd_calls[0]
        self.assertEqual(stream, DB_WRITE_STREAM_KEY)
        self.assertEqual(fields["event_type"], EVENT_OPENAI_TOKEN_USAGE)
        payload = json.loads(fields["payload"])["payload"]
        self.assertEqual(payload["openai_total_tokens"], 125)

    async def test_publisher_uses_assigned_db_write_redis_client(self):
        logger_db = _FakeLoggerDb()
        app_state_redis = _FakeRedis()
        db_write_redis = _FakeRedis()
        publisher = DbWriteEventPublisher(logger_db)
        publisher.set_client(db_write_redis)

        await publisher.finish_turn(
            turn_id=uuid.uuid4(),
            llm_response="Done.",
            response_source="general_llm",
        )

        self.assertEqual(app_state_redis.xadd_calls, [])
        self.assertEqual(len(db_write_redis.xadd_calls), 1)

    async def test_mark_small_talk_cache_hits_enqueues_event(self):
        logger_db = _FakeLoggerDb()
        redis = _FakeRedis()
        publisher = DbWriteEventPublisher(logger_db)
        publisher.set_client(redis)
        cache_id = uuid.uuid4()

        await publisher.mark_small_talk_cache_hits([cache_id])

        self.assertEqual(len(redis.xadd_calls), 1)
        stream, fields = redis.xadd_calls[0]
        self.assertEqual(stream, DB_WRITE_STREAM_KEY)
        self.assertEqual(fields["event_type"], EVENT_SMALL_TALK_CACHE_HITS)
        payload = json.loads(fields["payload"])["payload"]
        self.assertEqual(payload["cache_ids"], [str(cache_id)])

    async def test_save_small_talk_cache_entries_enqueues_event(self):
        logger_db = _FakeLoggerDb()
        redis = _FakeRedis()
        publisher = DbWriteEventPublisher(logger_db)
        publisher.set_client(redis)
        entry = SmallTalkCacheEntry(
            query_text="Hey, can you hear me?",
            normalized_query="hey can you hear me",
            query_hash="small-talk-hash",
            response_text="Yes, I can hear you.",
            small_talk_type="greeting",
            classification=ClassificationItem(
                intent="QUESTION_INTENT",
                category="SMALL_TALK_Q",
                subcategory="GENERAL",
                confidence=0.95,
            ),
            embedding=[1.0] + [0.0] * 1023,
            expires_at=datetime.now(timezone.utc),
        )

        queued = await publisher.save_small_talk_cache_entries([entry])

        self.assertTrue(queued)
        self.assertEqual(len(redis.xadd_calls), 1)
        stream, fields = redis.xadd_calls[0]
        self.assertEqual(stream, DB_WRITE_STREAM_KEY)
        self.assertEqual(fields["event_type"], EVENT_SMALL_TALK_CACHE_SAVE)
        payload = json.loads(fields["payload"])["payload"]
        self.assertEqual(payload["entries"][0]["normalized_query_hash"], "small-talk-hash")
        self.assertEqual(payload["entries"][0]["response_text"], "Yes, I can hear you.")


if __name__ == "__main__":
    unittest.main()
