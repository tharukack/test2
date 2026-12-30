"""Keep live OpenAI sessions between authenticated mobile connections."""

import asyncio
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
import logging
from time import monotonic

from app.services.realtime_provider import RealtimeSession


log = logging.getLogger(__name__)
REALTIME_IDLE_SECONDS = 600


@dataclass
class IdleSession:
    realtime: RealtimeSession
    resources: AsyncExitStack
    app_fields: dict
    expires_at: float
    expiry: asyncio.Task = field(init=False)


class RealtimeSessionCache:
    def __init__(self, idle_seconds=REALTIME_IDLE_SECONDS):
        self.idle_seconds = idle_seconds
        self.idle: dict[str, IdleSession] = {}
        self.expirations: set[asyncio.Task] = set()

    async def take(self, key: str) -> IdleSession | None:
        session = self.idle.pop(key, None)
        if session is None:
            return None
        session.expiry.cancel()
        if monotonic() < session.expires_at and session.realtime.reusable:
            return session
        await session.resources.aclose()
        return None

    def keep(self, key: str, realtime: RealtimeSession, resources: AsyncExitStack, app_fields: dict):
        session = IdleSession(realtime, resources, app_fields, monotonic() + self.idle_seconds)
        expiry = session.expiry = asyncio.create_task(self._expire(key, session))
        self.idle[key] = session
        self.expirations.add(expiry)
        expiry.add_done_callback(self.expirations.discard)

    async def _expire(self, key: str, session: IdleSession):
        await asyncio.wait({session.realtime.reader}, timeout=max(0, session.expires_at - monotonic()))
        if self.idle.get(key) is session:
            del self.idle[key]
            try:
                await session.resources.aclose()
            except Exception as error:
                log.warning("Closing idle Realtime session failed kind=%s", type(error).__name__)

    async def aclose(self):
        remaining = list(self.idle.values())
        self.idle.clear()
        for session in remaining:
            session.expiry.cancel()
        await asyncio.gather(
            *self.expirations, *(session.resources.aclose() for session in remaining),
            return_exceptions=True,
        )
