from app.services.session.bugsy_session import BugsySession
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from typing import Any, Optional, Callable, Awaitable
import time
import asyncio
import time
import logging
import json


SESSION_TIMEOUT_SECONDS = 15 * 60  # 15 minutes

logger = logging.getLogger(__name__)
    
class SessionManager:
    def __init__(self):
        self._sockets: dict[str, WebSocket] = {}
        self._drop_hook: Optional[Callable[[str], Awaitable[None]]] = None
        self._redis = None

    def set_drop_hook(self, hook: Callable[[str], Awaitable[None]]):
        self._drop_hook = hook

    def set_client(self, redis_client):
        self._redis = redis_client

    def _ensure_client(self):
        if self._redis is None:
            raise RuntimeError("Session Redis client has not been initialized")

    def _session_key(self, patient_id: str) -> str:
        return f"bugsy:session:{patient_id}"

    async def cleanup_loop(self):
        while True:
            now = time.time()
            expired: list[str] = []

            for pid in list(self._sockets.keys()):
                session = await self.get_session(pid)
                if session is None or now - session.lastActive > SESSION_TIMEOUT_SECONDS:
                    expired.append(pid)

            for pid in expired:
                await self.force_close(pid)

            await asyncio.sleep(60)  # check every minute

    async def register(self, patient_id: str, ws: WebSocket) -> BugsySession:
        self._sockets[patient_id] = ws
        session = await self.get_session(patient_id)
        if session is None:
            session = BugsySession(patientId=patient_id)
            await self.save_session(session)
        else:
            await self.update_fields(session.patientId, {})
        return session

    async def get_session(self, patient_id: str) -> Optional[BugsySession]:
        self._ensure_client()
        raw = await self._redis.hgetall(self._session_key(patient_id))
        if not raw:
            return None
        return BugsySession.from_redis_hash(raw)

    async def save_session(self, session: BugsySession):
        self._ensure_client()
        session.lastActive = time.time()
        key = self._session_key(session.patientId)
        payload = session.to_redis_hash()
        if payload:
            await self._redis.hset(key, mapping=payload)
        await self._redis.expire(key, SESSION_TIMEOUT_SECONDS)

    async def update_fields(self, patient_id: str, fields: dict[str, Any]):
        self._ensure_client()
        if not patient_id:
            return

        key = self._session_key(patient_id)
        effective_fields = dict(fields)
        effective_fields["lastActive"] = time.time()
        mapping = {
            field: json.dumps(value)
            for field, value in effective_fields.items()
            if value is not None
        }

        if mapping:
            await self._redis.hset(key, mapping=mapping)

        delete_fields = [field for field, value in effective_fields.items() if value is None]
        if delete_fields:
            await self._redis.hdel(key, *delete_fields)

        await self._redis.expire(key, SESSION_TIMEOUT_SECONDS)

    async def delete_session(self, patient_id: str):
        self._ensure_client()
        await self._redis.delete(self._session_key(patient_id))

    async def unregister(self, patient_id: Optional[str]):
        if not patient_id:
            return
        self._sockets.pop(patient_id, None)
        await self.delete_session(patient_id)
        if self._drop_hook:
            await self._drop_hook(patient_id)

    async def force_close(self, patient_id: str):
        ws = self._sockets.pop(patient_id, None)
        await self.delete_session(patient_id)
        if self._drop_hook:
            await self._drop_hook(patient_id)
        logger.debug(f"Session timeout for id: {patient_id}")

        if ws:
            try:
                await ws.close(code=1000, reason=f"Timeout for patient {patient_id}")
            except Exception:
                pass

    
