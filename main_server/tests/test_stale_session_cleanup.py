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
    sys.modules["asyncpg"] = types.SimpleNamespace(
        Pool=object,
        create_pool=None,
    )

from app.services import query_logger_service as query_logger_module  # noqa: E402
from app.services.query_logger_service import QueryLoggerService  # noqa: E402


class _FakeConn:
    def __init__(self, rows):
        self.rows = rows
        self.fetch_calls = []

    async def fetch(self, sql, *args):
        self.fetch_calls.append((sql, args))
        return self.rows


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


class StaleSessionCleanupTests(unittest.IsolatedAsyncioTestCase):
    async def test_finish_stale_sessions_uses_activity_cutoff_and_excludes_active_runtime_sessions(self):
        ended_session_id = uuid.uuid4()
        runtime_active_session_id = uuid.uuid4()
        conn = _FakeConn([{"session_id": ended_session_id}])
        pool = _FakePool(conn)

        original_get_pool = query_logger_module.get_pool

        async def fake_get_pool():
            return pool

        query_logger_module.get_pool = fake_get_pool
        try:
            service = QueryLoggerService()
            count = await service.finish_stale_sessions(
                max_idle_seconds=900,
                active_session_ids={str(runtime_active_session_id), "not-a-uuid"},
            )
        finally:
            query_logger_module.get_pool = original_get_pool

        self.assertEqual(count, 1)
        self.assertEqual(len(conn.fetch_calls), 1)
        sql, args = conn.fetch_calls[0]
        self.assertIn("conversation_turns", sql)
        self.assertIn("conversation_messages", sql)
        self.assertIn("NOT (s.session_id = ANY($2::uuid[]))", sql)
        self.assertEqual(args[0], 900.0)
        self.assertEqual(args[1], [runtime_active_session_id])


if __name__ == "__main__":
    unittest.main()
