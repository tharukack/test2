import sys
import types
import unittest
import uuid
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
    EVENT_TURN_CLEANED,
    DbWriteEventPublisher,
)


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

    def build_norm_pairs(self, normalized_list):
        return [(uuid.uuid4(), text) for text in normalized_list]

    async def save_cleaning_and_classification(self, **kwargs):
        self.saved_cleaning.append(kwargs)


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
        )

        self.assertEqual(len(norm_pairs), 1)
        self.assertEqual(len(redis.xadd_calls), 1)
        stream, fields = redis.xadd_calls[0]
        self.assertEqual(stream, DB_WRITE_STREAM_KEY)
        self.assertEqual(fields["event_type"], EVENT_TURN_CLEANED)
        self.assertEqual(logger_db.saved_cleaning, [])

    async def test_save_cleaning_falls_back_when_redis_enqueue_fails(self):
        logger_db = _FakeLoggerDb()
        redis = _FakeRedis(fail=True)
        publisher = DbWriteEventPublisher(logger_db)
        publisher.set_client(redis)

        with self.assertLogs("app.services.db_write_event_service", level="ERROR"):
            await publisher.save_cleaning_and_classification(
                turn_id=uuid.uuid4(),
                cleaned_list=["Can I wear it swimming?"],
                normalized_list=["can i wear heartbug swimming?"],
                is_small_talk=False,
                needs_web_search=False,
                calming_response="",
                small_talk_response="",
                classification=[],
            )

        self.assertEqual(len(logger_db.saved_cleaning), 1)
        self.assertEqual(
            logger_db.saved_cleaning[0]["normalized_list"],
            ["can i wear heartbug swimming?"],
        )


if __name__ == "__main__":
    unittest.main()
