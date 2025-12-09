from collections import defaultdict, deque
from typing import List, Dict, Any

class ChatHistoryManager:
    def __init__(self, max_history: int = 6):
        # 6 items = 3 turns of user+assistant = 3 exchanges
        self.histories: Dict[str, deque] = defaultdict(lambda: deque(maxlen=max_history))
        self.tempHistory: Dict[str,List[Any]] = defaultdict(list)

    # def add_user_message(self, device_id: str, message: str):
    #     self.histories[device_id].append({
    #         "role": "user",
    #         "content": message
    #     })

    def add_user_message_temp(self, device_id: str, message: str):
        self.tempHistory[device_id].append({
            "role": "user",
            "content": message
        })

    # def add_assistant_message(self, device_id: str, message: str):
    #     self.histories[device_id].append({
    #         "role": "assistant",
    #         "content": message
    #     })

    def add_assistant_message_temp(self, device_id: str, message: str):
        self.tempHistory[device_id].append({
            "role": "assistant",
            "content": message
        })

    def add_to_history_from_temp(self, device_id: str):
        if self.tempHistory[device_id]:
            self.histories[device_id].extend(
                self.tempHistory[device_id]
            )
            self.tempHistory[device_id].clear()
    

    def get_history(self, device_id: str) -> List[Dict[str, str]]:
        return list(self.histories[device_id])
    
    def get_history_temp(self, device_id: str) -> List[Dict[str, str]]:
        return list(self.tempHistory[device_id])

    def clear(self, device_id: str):
        if device_id in self.histories:
            self.histories[device_id].clear()

    def clear_temp_history(self, device_id: str):
        if device_id in self.tempHistory:
            self.tempHistory[device_id].clear()

    def get_last_assistant_message(self, device_id: str) -> str | None:
        """Return the latest assistant message from history, or None if not found."""
        history = self.histories.get(device_id, [])

        for item in reversed(history):
            if item.get("role") == "assistant":
                return item.get("content")

        return None

    def get_history_for_responses_api(self,system_prompt: str, chat_history: list):
        messages = []

        # SYSTEM MESSAGE (Playground input_text format)
        messages.append({
            "role": "system",
            "content": [
                {
                    "type": "input_text",
                    "text": system_prompt
                }
            ]
        })

        # HISTORY MESSAGES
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