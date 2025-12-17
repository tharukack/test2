# app/services/llm_service.py
import httpx
import json
import logging
from typing import Optional
from typing import AsyncGenerator
import re
from app.prompts.llm_prompts import CLEAN_PROMPT, RESPONSE_PROMPT
from app.types.output_llm_type import *

logger = logging.getLogger(__name__)

class LLMService:
    """
    Handles all communication with the local LLM server (Ollama)
    """

    def __init__(
        self,
        base_url: str = "http://localhost:11434/api/generate",
        model: str = "bugsy-mistral",
        timeout: float = 60.0,
    ):
        self.base_url = base_url
        self.model = model
        self.timeout = timeout

    # 1. Non-streaming call (cleaning)

    async def _call_model(self, prompt: str, temperature: float = 0.2) -> Optional[str]:
        """
        Internal method to call the LLM via Ollama's API.
        """
        payload = {
            "model": self.model,
            "prompt": prompt.strip(),
            "stream": False,
            "options": {
            "temperature": temperature,
            "num_predict": 256,
            "stop": ["Note:", "Explanation:", "Summary:"],
            },
            "format": CleanOutput.model_json_schema()
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(self.base_url, json=payload)
                response.raise_for_status()
                data = response.json()
                return data.get("response", "").strip()

        except httpx.RequestError as e:
            logger.error(f"LLM server connection error: {e}")
        except httpx.HTTPStatusError as e:
            logger.error(f"LLM server returned error {e.response.status_code}: {e.response.text}")
        except Exception as e:
            logger.exception(f"Unexpected LLM error: {e}")

        return None
    
        
    # 2. TRUE streaming token generator (for voice)

    async def stream_tokens(self, prompt: str, temperature: float = 0.2) -> AsyncGenerator[str, None]:
        """
        Streams raw tokens from Ollama as they are generated.
        """
        payload = {
            "model": self.model,
            "prompt": prompt.strip(),
            "stream": True,
            "options": {
                "temperature": temperature,
                "num_predict": 256,
            },
        }

        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream("POST", self.base_url, json=payload) as response:
                response.raise_for_status()

                async for line in response.aiter_lines():
                    if not line:
                        continue

                    try:
                        event = json.loads(line)
                        token = event.get("response")
                        if token:
                            yield token
                    except json.JSONDecodeError:
                        continue


    async def clean_transcription(self, text: str) -> Optional[str]:
        """
        Cleans and normalizes raw transcription text using the LLM.
        """
        prompt = CLEAN_PROMPT.format(user_text=text)
        return await self._call_model(prompt, temperature=0.2)
    

    async def stream_response_phrases(self, query: str, context: str, temperature: float = 0.4, min_words: int = 10) -> AsyncGenerator[str, None]:
        """
        Streams from Ollama token-by-token but returns larger natural phrases for TTS.
        """
        prompt = RESPONSE_PROMPT.format(query=query, knowledge_snippet=context)

        buffer = ""
        # Helper to count words robustly (ignores punctuation)
        def _word_count(text: str) -> int:
            return len(re.findall(r"\b\w+(?:['-]\w+)?\b", text))

        async for token in self.stream_tokens(prompt, temperature=temperature):
            buffer += token

            # 1. Sentence-based split (no space needed)
            if buffer.endswith((".", "!", "?")):
                if _word_count(buffer) >= min_words:
                    yield buffer.strip()
                    buffer = ""
                continue

            # 2. Commas / pauses
            if buffer.endswith((",", ";")):
                if _word_count(buffer) >= min_words:
                    yield buffer.strip()
                    buffer = ""
                continue

            # 3. Length-based natural split
            if len(buffer) > 60 and token.endswith(" "):
                if _word_count(buffer) >= min_words:
                    yield buffer.strip()
                    buffer = ""
                continue

        # Emit any final remainder (always, even if short)
        if buffer.strip():
            yield buffer.strip()
