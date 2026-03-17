from app.services.session.bugsy_session import BugsySession
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from typing import Optional, Callable, Awaitable
import time
import asyncio
import time
import logging


SESSION_TIMEOUT_SECONDS = 15 * 60  # 15 minutes

logger = logging.getLogger(__name__)
    
class SessionManager:
    def __init__(self):
        # key could be device_id or patient_id depending on your design
        self._sessions: dict[str, BugsySession] = {}
        self._sockets: dict[str, WebSocket] = {}
        self._drop_hook: Optional[Callable[[str], Awaitable[None]]] = None

    def set_drop_hook(self, hook: Callable[[str], Awaitable[None]]):
        self._drop_hook = hook

    async def cleanup_loop(self):
        while True:
            now = time.time()
            expired = [
                pid for pid, session in self._sessions.items()
                if now - session.lastActive > SESSION_TIMEOUT_SECONDS
            ]

            for pid in expired:
                await self.force_close(pid)

            await asyncio.sleep(60)  # check every minute

    def register(self, patient_id: str, ws: WebSocket) -> BugsySession:
        self._sockets[patient_id] = ws
        session = self._sessions.get(patient_id)
        if session is None:
            session = BugsySession(patientId=patient_id)
            self._sessions[patient_id] = session
        session.lastActive = time.time()
        return session

    def get_session(self, patient_id: str) -> Optional[BugsySession]:
        return self._sessions.get(patient_id)

    async def unregister(self, patient_id: Optional[str]):
        if not patient_id:
            return
        self._sockets.pop(patient_id, None)
        self._sessions.pop(patient_id, None)
        if self._drop_hook:
            await self._drop_hook(patient_id)
        # Optionally: keep the session or delete it
        # self._sessions.pop(device_id, None)

    # def touch(self, patient_id: str):
    #     session = self._sessions.get(patient_id)
    #     if session:
    #         session.lastActive = time.time()

    async def force_close(self, patient_id: str):
        ws = self._sockets.pop(patient_id, None)
        self._sessions.pop(patient_id, None)
        if self._drop_hook:
            await self._drop_hook(patient_id)
        logger.debug(f"Session timeout for id: {patient_id}")

        if ws:
            try:
                await ws.close(code=1000, reason=f"Timeout for patient {patient_id}")
            except Exception:
                pass

    
