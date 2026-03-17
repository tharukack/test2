import json
from typing import List, Dict, Any, Optional


class ChatHistoryManager:
    def __init__(self, max_history: int = 12, ttl_seconds: int = 1800):
        self.max_history = max_history
        self.ttl_seconds = ttl_seconds
        self._redis = None

    def set_client(self, redis_client):
        self._redis = redis_client

    def _ensure_client(self):
        if self._redis is None:
            raise RuntimeError("Chat history Redis client has not been initialized")

    def _history_key(self, device_id: str) -> str:
        return f"bugsy:history:{device_id}"

    def _temp_key(self, device_id: str) -> str:
        return f"bugsy:history_temp:{device_id}"

    async def add_user_message_temp(self, device_id: str, message: str):
        await self._append_message(self._temp_key(device_id), "user", message)

    async def add_assistant_message_temp(self, device_id: str, message: str):
        await self._append_message(self._temp_key(device_id), "assistant", message)

    async def _append_message(self, key: str, role: str, message: str):
        self._ensure_client()
        payload = json.dumps({
            "role": role,
            "content": message,
        })
        await self._redis.rpush(key, payload)
        await self._redis.expire(key, self.ttl_seconds)

    async def add_to_history_from_temp(self, device_id: str):
        self._ensure_client()
        temp_key = self._temp_key(device_id)
        history_key = self._history_key(device_id)

        messages = await self._redis.lrange(temp_key, 0, -1)
        if not messages:
            return

        await self._redis.rpush(history_key, *messages)
        await self._redis.ltrim(history_key, -self.max_history, -1)
        await self._redis.expire(history_key, self.ttl_seconds)
        await self._redis.delete(temp_key)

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
