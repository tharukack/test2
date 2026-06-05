import hashlib
import logging
from dataclasses import dataclass
from typing import Any


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    count: int = 0
    retry_after_seconds: int = 60


class WebSocketRateLimiter:
    def __init__(
        self,
        *,
        enabled: bool,
        max_per_minute: int,
        key_prefix: str = "bugsy:ws_pre_auth_rate",
        window_seconds: int = 60,
    ):
        self.enabled = enabled
        self.max_per_minute = max_per_minute
        self.key_prefix = key_prefix
        self.window_seconds = window_seconds

    def _key_for_ip(self, client_ip: str) -> str:
        ip_hash = hashlib.sha256(client_ip.encode("utf-8")).hexdigest()
        return f"{self.key_prefix}:{ip_hash}"

    async def check(self, redis_client: Any, client_ip: str | None) -> RateLimitDecision:
        if not self.enabled or self.max_per_minute <= 0:
            return RateLimitDecision(allowed=True)

        if redis_client is None:
            logger.warning("WebSocket pre-auth rate limiter enabled but Redis client is missing")
            return RateLimitDecision(allowed=True)

        ip = (client_ip or "unknown").strip() or "unknown"
        key = self._key_for_ip(ip)

        try:
            count = int(await redis_client.incr(key))
            if count == 1:
                await redis_client.expire(key, self.window_seconds)

            retry_after = self.window_seconds
            try:
                ttl = int(await redis_client.ttl(key))
                if ttl > 0:
                    retry_after = ttl
            except Exception:
                logger.debug("Could not read WebSocket rate limit TTL for ip=%s", ip, exc_info=True)

            return RateLimitDecision(
                allowed=count <= self.max_per_minute,
                count=count,
                retry_after_seconds=retry_after,
            )
        except Exception:
            logger.exception("WebSocket pre-auth rate limiter failed; allowing request")
            return RateLimitDecision(allowed=True)
