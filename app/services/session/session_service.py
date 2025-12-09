from app.services.session.bugsy_session import BugsySession
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from typing import Optional
import time
    

class SessionManager:
    def __init__(self):
        # key could be device_id or patient_id depending on your design
        self._sessions: dict[str, BugsySession] = {}
        self._sockets: dict[str, WebSocket] = {}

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

    def unregister(self, patient_id: Optional[str]):
        if not patient_id:
            return
        self._sockets.pop(patient_id, None)
        # Optionally: keep the session or delete it
        # self._sessions.pop(device_id, None)
