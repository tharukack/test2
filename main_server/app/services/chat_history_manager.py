import json
import logging
import uuid
from typing import List, Dict, Any, Optional

from app.services.session.bugsy_session import BugsySession


logger = logging.getLogger(__name__)


class ChatHistoryManager:
    def __init__(self, max_history: int = 12, ttl_seconds: int = 1800):
        self.max_history = max_history
        self.ttl_seconds = ttl_seconds
        self._redis = None
        self._logger = None

    def set_client(self, redis_client):
        self._redis = redis_client

    def set_message_logger(self, logger):
        self._logger = logger

    def _ensure_client(self):
        if self._redis is None:
            raise RuntimeError("Chat history Redis client has not been initialized")

    def _history_key(self, device_id: str) -> str:
        return f"bugsy:history:{device_id}"

    def _temp_key(self, device_id: str) -> str:
        return f"bugsy:history_temp:{device_id}"

    async def add_user_message_temp(self, session: BugsySession, message: str, turn_id: Optional[uuid.UUID] = None):
        await self._append_message(session, "user", message, turn_id=turn_id)

    async def add_user_message(
        self,
        session: BugsySession,
        message: str,
        turn_id: Optional[uuid.UUID] = None,
    ):
        await self._append_message(
            session,
            "user",
            message,
            turn_id=turn_id,
            use_temp_history=False,
        )

    async def add_assistant_message_temp(
        self,
        session: BugsySession,
        message: str,
        turn_id: Optional[uuid.UUID] = None,
        synced_with_hb: bool = False,
    ):
        await self._append_message(session, "assistant", message, turn_id=turn_id, synced_with_hb=synced_with_hb)

    async def add_assistant_message(
        self,
        session: BugsySession,
        message: str,
        turn_id: Optional[uuid.UUID] = None,
        synced_with_hb: bool = False,
    ):
        await self._append_message(
            session,
            "assistant",
            message,
            turn_id=turn_id,
            synced_with_hb=synced_with_hb,
            use_temp_history=False,
        )

    async def _append_message(
        self,
        session: BugsySession,
        role: str,
        message: str,
        turn_id: Optional[uuid.UUID] = None,
        synced_with_hb: bool = False,
        use_temp_history: bool = True,
    ):
        self._ensure_client()
        key = self._temp_key(session.patientId) if use_temp_history else self._history_key(session.patientId)
        message_id = uuid.uuid4()
        payload = json.dumps({
            "message_id": str(message_id),
            "session_id": session.sessionId,
            "turn_id": str(turn_id) if turn_id is not None else None,
            "role": role,
            "content": message,
            "synced_with_hb": synced_with_hb,
        })
        pipe = self._redis.pipeline(transaction=False)
        pipe.rpush(key, payload)
        if not use_temp_history:
            pipe.ltrim(key, -self.max_history, -1)
        pipe.expire(key, self.ttl_seconds)
        await pipe.execute()

        if not use_temp_history and self._logger is not None and session.sessionId is not None:
            await self._logger.add_message(
                message_id=message_id,
                session_id=uuid.UUID(session.sessionId),
                turn_id=turn_id,
                patient_id=session.patientId,
                role=role,
                text=message,
                synced_with_hb=synced_with_hb,
            )

    async def add_to_history_from_temp(self, session: BugsySession):
        self._ensure_client()
        temp_key = self._temp_key(session.patientId)
        history_key = self._history_key(session.patientId)

        payloads = await self._redis.lrange(temp_key, 0, -1)
        if not payloads:
            return

        pipe = self._redis.pipeline(transaction=False)
        pipe.rpush(history_key, *payloads)
        pipe.ltrim(history_key, -self.max_history, -1)
        pipe.expire(history_key, self.ttl_seconds)
        pipe.delete(temp_key)
        await pipe.execute()

        if self._logger is None:
            return

        messages = [json.loads(item) for item in payloads]
        db_messages = []
        for item in messages:
            session_id = item.get("session_id") or session.sessionId
            if session_id is None:
                continue
            turn_id = item.get("turn_id")
            db_messages.append({
                "message_id": uuid.UUID(item["message_id"]) if item.get("message_id") else uuid.uuid4(),
                "session_id": uuid.UUID(session_id),
                "turn_id": uuid.UUID(turn_id) if turn_id else None,
                "patient_id": session.patientId,
                "role": item["role"],
                "text": item["content"],
                "synced_with_hb": item.get("synced_with_hb", False),
            })

        if not db_messages:
            return

        if hasattr(self._logger, "add_messages"):
            await self._logger.add_messages(db_messages)
            return

        for item in db_messages:
            await self._logger.add_message(**item)

    async def get_history(self, device_id: str) -> List[Dict[str, str]]:
        return await self._load_messages(self._history_key(device_id))

    async def get_history_temp(self, device_id: str) -> List[Dict[str, str]]:
        return await self._load_messages(self._temp_key(device_id))

    async def _load_messages(self, key: str) -> List[Dict[str, str]]:
        self._ensure_client()
        items = await self._redis.lrange(key, 0, -1)
        return [json.loads(item) for item in items]

    async def clear(self, device_id: str):
        self._ensure_client()
        await self._redis.delete(self._history_key(device_id))

    async def clear_temp_history(self, device_id: str):
        self._ensure_client()
        await self._redis.delete(self._temp_key(device_id))

    async def drop(self, device_id: str):
        self._ensure_client()
        await self._redis.delete(self._history_key(device_id), self._temp_key(device_id))

    async def get_last_assistant_message(self, device_id: str) -> Optional[str]:
        history = await self.get_history(device_id)

        for item in reversed(history):
            if item.get("role") == "assistant":
                return item.get("content")

        return None

    def get_history_for_responses_api(self, system_prompt: str, chat_history: list):
        messages = []

        messages.append({
            "role": "system",
            "content": [
                {
                    "type": "input_text",
                    "text": system_prompt
                }
            ]
        })

        for item in chat_history:
            role = item["role"]
            text = item["content"]

            messages.append({
                "role": role,
                "content": [
                    {
                        "type": "input_text" if role == "user" else "output_text",
                        "text": text
                    }
                ]
            })

        return messages
