import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.websocket_rate_limiter import WebSocketRateLimiter  # noqa: E402


class _FakeRedis:
    def __init__(self):
        self.values = {}
        self.expiries = {}

    async def incr(self, key):
        self.values[key] = self.values.get(key, 0) + 1
        return self.values[key]

    async def expire(self, key, seconds):
        self.expiries[key] = seconds
        return True

    async def ttl(self, key):
        return self.expiries.get(key, -1)


class WebSocketRateLimiterTests(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_limiter_allows_without_redis(self):
        limiter = WebSocketRateLimiter(enabled=False, max_per_minute=1)

        decision = await limiter.check(None, "203.0.113.10")

        self.assertTrue(decision.allowed)

    async def test_allows_until_per_minute_limit_then_blocks(self):
        redis = _FakeRedis()
        limiter = WebSocketRateLimiter(enabled=True, max_per_minute=2)

        first = await limiter.check(redis, "203.0.113.10")
        second = await limiter.check(redis, "203.0.113.10")
        third = await limiter.check(redis, "203.0.113.10")

        self.assertTrue(first.allowed)
        self.assertTrue(second.allowed)
        self.assertFalse(third.allowed)
        self.assertEqual(third.count, 3)
        self.assertEqual(third.retry_after_seconds, 60)

    async def test_missing_redis_fails_open(self):
        limiter = WebSocketRateLimiter(enabled=True, max_per_minute=1)

        decision = await limiter.check(None, "203.0.113.10")

        self.assertTrue(decision.allowed)


if __name__ == "__main__":
    unittest.main()
