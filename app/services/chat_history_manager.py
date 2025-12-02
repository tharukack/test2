from collections import defaultdict, deque
from typing import List, Dict

class ChatHistoryManager:
    def __init__(self, max_history: int = 6):
        # 6 items = 3 turns of user+assistant = 3 exchanges
        self.histories: Dict[str, deque] = defaultdict(lambda: deque(maxlen=max_history))

    def add_user_message(self, device_id: str, message: str):
        self.histories[device_id].append({
            "role": "user",
            "content": message
        })

    def add_assistant_message(self, device_id: str, message: str):
        self.histories[device_id].append({
            "role": "assistant",
            "content": message
        })

    def get_history(self, device_id: str) -> List[Dict[str, str]]:
        return list(self.histories[device_id])

    def clear(self, device_id: str):
        if device_id in self.histories:
            self.histories[device_id].clear()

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