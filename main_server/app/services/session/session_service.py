from app.services.session.bugsy_session import BugsySession
from fastapi import WebSocket
from starlette.websockets import WebSocketState
from typing import Any, Optional, Callable, Awaitable
import time
import asyncio
import logging
import json


SESSION_TIMEOUT_SECONDS = 15 * 60  # 15 minutes

logger = logging.getLogger(__name__)


def _json_dumps(value: Any) -> str:
    return json.dumps(value, default=str)
    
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

    def is_current_socket(self, patient_id: Optional[str], ws: Optional[WebSocket]) -> bool:
        if not patient_id or ws is None:
            return False
        return self._sockets.get(patient_id) is ws

    async def _close_socket_if_open(self, ws: WebSocket, patient_id: str, reason: str):
        if (
            ws.client_state == WebSocketState.DISCONNECTED
            or ws.application_state == WebSocketState.DISCONNECTED
        ):
            return

        try:
            await ws.close(code=1000, reason=reason)
        except RuntimeError:
            logger.debug(
                "Websocket already closed while replacing patient_id=%s",
                patient_id,
                exc_info=True,
            )
        except Exception:
            logger.debug(
                "Failed to close replaced websocket for patient_id=%s",
                patient_id,
                exc_info=True,
            )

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
        existing_ws = self._sockets.get(patient_id)
        self._sockets[patient_id] = ws

        if existing_ws is not None and existing_ws is not ws:
            await self._close_socket_if_open(
                existing_ws,
                patient_id,
                f"Replaced by a newer connection for patient {patient_id}",
            )

        session = await self.get_session(patient_id)
        if session is None:
            session = BugsySession(patientId=patient_id)
            await self.save_session(session)
        else:
            await self.update_fields(session.patientId, {})
        return session

    async def get_session(self, patient_id: str) -> Optional[BugsySession]:
        self._ensure_client()
        key = self._session_key(patient_id)
        raw = await self._redis.hgetall(key)
        if not raw:
            return None

        try:
            return BugsySession.from_redis_hash(raw)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            logger.warning(
                "Dropping malformed session data for patient_id=%s key=%s raw=%s",
                patient_id,
                key,
                raw,
                exc_info=True,
            )
            await self._redis.delete(key)
            return None

    async def save_session(self, session: BugsySession):
        self._ensure_client()
        session.lastActive = time.time()
        key = self._session_key(session.patientId)
        payload = session.to_redis_hash()
        pipe = self._redis.pipeline(transaction=False)
        if payload:
            pipe.hset(key, mapping=payload)
        pipe.expire(key, SESSION_TIMEOUT_SECONDS)
        await pipe.execute()

    async def update_fields(self, patient_id: str, fields: dict[str, Any]):
        self._ensure_client()
        if not patient_id:
            return

        key = self._session_key(patient_id)
        effective_fields = dict(fields)
        effective_fields["lastActive"] = time.time()
        mapping = {
            field: _json_dumps(value)
            for field, value in effective_fields.items()
            if value is not None
        }

        delete_fields = [field for field, value in effective_fields.items() if value is None]
        pipe = self._redis.pipeline(transaction=False)
        if mapping:
            pipe.hset(key, mapping=mapping)
        if delete_fields:
            pipe.hdel(key, *delete_fields)
        pipe.expire(key, SESSION_TIMEOUT_SECONDS)
        await pipe.execute()

    async def delete_session(self, patient_id: str):
        self._ensure_client()
        await self._redis.delete(self._session_key(patient_id))

    async def active_session_ids(self) -> set[str]:
        self._ensure_client()
        session_ids: set[str] = set()
        cursor: int | str = 0

        while True:
            cursor, keys = await self._redis.scan(
                cursor=cursor,
                match="bugsy:session:*",
                count=500,
            )
            for key in keys:
                session_id = await self._redis.hget(key, "sessionId")
                if session_id:
                    session_ids.add(str(session_id))

            if int(cursor) == 0:
                break

        return session_ids

    async def unregister(self, patient_id: Optional[str], ws: Optional[WebSocket] = None):
        if not patient_id or not self.is_current_socket(patient_id, ws):
            return
        self._sockets.pop(patient_id, None)
        await self.delete_session(patient_id)
        if self._drop_hook:
            await self._drop_hook(patient_id)

    async def force_close(self, patient_id: str):
        ws = self._sockets.get(patient_id)
        logger.debug(f"Session timeout for id: {patient_id}")

        if ws:
            await self._close_socket_if_open(
                ws,
                patient_id,
                f"Timeout for patient {patient_id}",
            )
        else:
            await self.delete_session(patient_id)
            if self._drop_hook:
                await self._drop_hook(patient_id)

    
