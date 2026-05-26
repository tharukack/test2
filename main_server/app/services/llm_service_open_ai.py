# app/services/llm_service.py
import asyncio
import httpx
import json
import logging
from typing import Optional
from typing import AsyncGenerator
import re
from contextlib import nullcontext
from app.prompts.llm_prompts_open_ai import CLEAN_PROMPT, RESPONSE_PROMPT, RESPONSE_PROMPT_WEB_SEARCH, RESPONSE_PROMPT_WEB_RESULTS, AGREEMENT_PROMPT
from app.types.output_llm_type import *
from openai import OpenAI, AsyncOpenAI
from app.core.config import Config
from app.types.output_llm_type import OpenAICleanResponse, OpenAIWebSearchResponse, OpenAIAgreementDecision
from app.utils.text_utils import ends_with_urlish, parse_llm_json
from app.services.chat_history_manager import ChatHistoryManager
from datetime import datetime
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)
config = Config()
chat_history_manager = ChatHistoryManager()

BUGSY_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "BugsyPipelineResponse",
        "schema": OpenAICleanResponse.model_json_schema()
    }
}

BUGSY_RESPONSE_FORMAT_WEB = {
    "format": {
        "type": "json_schema",
        "name": "BugsyWebSearchResponse",
        "schema": {
            "type": "object",
            "properties": {
                "speakable_text": {
                    "type": "string",
                }
            },
            "required": ["speakable_text"],
            "additionalProperties": False
        }
    }
}

AGREEMENT_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "agreement_decision",
        "schema": {
            "type": "object",
            "properties": {
                "decision": {
                    "type": "string",
                    "enum": ["AGREE", "DISAGREE", "UNCERTAIN"]
                }
            },
            "required": ["decision"],
            "additionalProperties": False
        }
    }
}

current_datetime_msg = {
  "role": "system",
  "content": f'Current datetime (Australia/Sydney): {datetime.now(ZoneInfo("Australia/Sydney"))}. Treat this as factual ground truth.'
}


class LLMService:
    """
    Handles all communication with the local LLM server (Ollama)
    """

    def __init__(
        self,
        model: str = config.OPEN_AI_MODEL,
        client: AsyncOpenAI = AsyncOpenAI(api_key=config.OPEN_AI_KEY),
        timeout: float = 60.0,
    ):
        self.model = model
        self.client = client
        self.timeout = timeout
        self._chat_semaphore = asyncio.Semaphore(config.OPEN_AI_MAX_CONCURRENT)
        self._web_search_semaphore = asyncio.Semaphore(config.OPEN_AI_WEB_MAX_CONCURRENT)

    def _span(self, perf_trace, name: str):
        if perf_trace is not None and getattr(perf_trace, "enabled", False):
            return perf_trace.span(name)
        return nullcontext()

    async def _acquire(self, semaphore: asyncio.Semaphore, perf_trace, wait_span_name: str) -> None:
        with self._span(perf_trace, wait_span_name):
            await semaphore.acquire()

    # 1. Non-streaming call (cleaning)

    async def clean_transcription(
        self,
        raw_text: str = "",
        chat_history: list = [],
        perf_trace=None,
    ) -> Optional[str]:
        """
        Internal method to call openAI api.
        """
        messages=[
            {"role": "system", "content": CLEAN_PROMPT},
            current_datetime_msg,
            *chat_history,
            {"role": "user", "content": raw_text}
            ]
        
        history_str = "\n".join(
            f"[{i}] {m['role'].upper()}: {m['content'].strip()[:150]}"
            for i, m in enumerate(chat_history)
        )

        logger.warning(
            "\n===CHAT HISTORY===\n%s\nLATEST USER INPUT: %s\n===END===",
            history_str,
            raw_text.strip()
        )

        try:
            await self._acquire(self._chat_semaphore, perf_trace, "openai_clean_wait")
            try:
                response = await self.client.chat.completions.create(
                    model=self.model,
                    response_format=BUGSY_RESPONSE_FORMAT,
                    messages= messages
                )
            finally:
                self._chat_semaphore.release()

            return OpenAICleanResponse(**json.loads(response.choices[0].message.content))

        except httpx.RequestError as e:
            logger.error(f"LLM server connection error: {e}")
        except httpx.HTTPStatusError as e:
            logger.error(f"LLM server returned error {e.response.status_code}: {e.response.text}")
        except Exception as e:
            logger.exception(f"Unexpected LLM error: {e}")

        return None
    
        
    # 2. TRUE streaming token generator (for voice)

    async def stream_tokens(
        self,
        prompt: str,
        chat_history: list = [],
        temperature: float = 0.2,
        perf_trace=None,
        wait_span_name: str = "openai_chat_wait",
    ) -> AsyncGenerator[str, None]:
        """
        Streams raw tokens from openai as they are generated.
        """

        messages=[
            {"role": "system", "content": prompt},
            current_datetime_msg,
            *chat_history
            ]

        await self._acquire(self._chat_semaphore, perf_trace, wait_span_name)
        try:
            stream = await self.client.chat.completions.create(
                model=self.model,
                temperature=temperature,
                messages=messages,
                stream=True,
            )

            async for event in stream:
                delta = event.choices[0].delta
                if delta and delta.content:
                    yield delta.content
        finally:
            self._chat_semaphore.release()


    async def stream_response_phrases(
        self,
        context: list,
        chat_history: list = [],
        temperature: float = 0.4,
        min_words: int = 10,
        perf_trace=None,
    ) -> AsyncGenerator[str, None]:
        """
        Streams from Ollama token-by-token but returns larger natural phrases for TTS.
        """
        prompt = RESPONSE_PROMPT.format(context="\n".join(context) if context else "No relevant KB results.")

        # buffer = ""
        # Helper to count words robustly (ignores punctuation)
        # def _word_count(text: str) -> int:
        #     return len(re.findall(r"\b\w+(?:['-]\w+)?\b", text))

        # async for token in self.stream_tokens(prompt, temperature=temperature):
        #     buffer += token

        #     # 1. Sentence-based split (no space needed)
        #     if buffer.endswith((".", "!", "?")) and not ends_with_urlish(buffer):
        #         if _word_count(buffer) >= min_words:
        #             yield buffer.strip()
        #             buffer = ""
        #         continue

        # # Emit any final remainder (always, even if short)
        # if buffer.strip():
        #     yield buffer.strip()

        async for token in self.stream_tokens(
            chat_history=chat_history,
            prompt=prompt,
            temperature=temperature,
            perf_trace=perf_trace,
            wait_span_name="openai_general_wait",
        ):
            yield token


    async def web_search_response(
        self,
        chat_history: list = [],
        temperature: float = 0.4,
        min_words: int = 10,
        perf_trace=None,
    ) -> AsyncGenerator[str, None]:
        """
        Streams raw tokens from openai as they are generated. Web tool
        """

        messages = chat_history_manager.get_history_for_responses_api(RESPONSE_PROMPT_WEB_SEARCH,chat_history)
        
        await self._acquire(self._web_search_semaphore, perf_trace, "openai_web_wait")
        try:
            response = await self.client.responses.create(
                model=self.model,
                temperature= temperature,
                input=messages,
                include=["web_search_call.action.sources"],
                max_output_tokens=2048,
                text= BUGSY_RESPONSE_FORMAT_WEB,
                tools=[
                        {
                            "type": "web_search",
                            "user_location": {
                                "type": "approximate",
                                "country": "AU",
                                "region": "NSW",
                                "city": "Sydney"
                            },
                            "search_context_size": "medium"
                        },
                    ],
            )
        finally:
            self._web_search_semaphore.release()

        search_results = parse_llm_json(response.output_text)
        logger.info(f"WEB SEARCH: {search_results}")

        prompt = RESPONSE_PROMPT_WEB_RESULTS.format(context= search_results)

        async for token in self.stream_tokens(
            chat_history=chat_history,
            prompt=prompt,
            temperature=temperature,
            perf_trace=perf_trace,
            wait_span_name="openai_web_response_wait",
        ):
            yield token


    async def classify_agreement(
        self,
        user_reply: str,
        assistant_question: str = "",
        perf_trace=None,
    ) -> Optional[OpenAIAgreementDecision]:

        prompt = AGREEMENT_PROMPT.format(
            assistant_question=assistant_question.strip(),
            user_reply=user_reply.strip(),
        )

        messages = [
            {"role": "system", "content": prompt},
        ]

        try:
            await self._acquire(self._chat_semaphore, perf_trace, "openai_agreement_wait")
            try:
                resp = await self.client.chat.completions.create(
                    model=self.model,
                    response_format=AGREEMENT_RESPONSE_FORMAT,
                    messages=messages,
                )
            finally:
                self._chat_semaphore.release()

            return OpenAIAgreementDecision(**json.loads(resp.choices[0].message.content))

        except Exception as e:
            logger.exception(f"Agreement classification failed: {e}")
            return None

