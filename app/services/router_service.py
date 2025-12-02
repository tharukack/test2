class IntentRouter:
    def __init__(self, local_llm=None):
        self.local_llm = local_llm

    async def handle(self, intent, text):
        if intent == "START_RECORDING":
            return "Starting recording session..."
        elif intent == "QUESTION":
            if self.local_llm:
                return self.local_llm.query(text)
            return "I'm not sure, please ask again."
        else:
            return f"Unhandled intent: {intent}"
