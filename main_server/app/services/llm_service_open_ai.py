# app/services/llm_service.py
import asyncio
import httpx
import json
import logging
import time
from dataclasses import dataclass
from typing import Optional, Sequence
from typing import AsyncGenerator
import re
from contextlib import nullcontext
from app.prompts.llm_prompts_open_ai import (
    AGREEMENT_PROMPT,
    CACHE_COMBINER_SYSTEM_PROMPT,
    CACHE_COMBINER_USER_PROMPT,
    CLEAN_PROMPT,
    COMBINABLE_ANSWER_SYSTEM_PROMPT,
    COMBINABLE_ANSWER_USER_PROMPT,
    RESPONSE_PROMPT,
    RESPONSE_PROMPT_WEB_RESULTS,
    RESPONSE_PROMPT_WEB_SEARCH,
)
from app.types.output_llm_type import *
from openai import OpenAI, AsyncOpenAI
from app.core.config import Config
from app.types.output_llm_type import (
    CleanResponseValidationError,
    OpenAICleanResponse,
    OpenAIAgreementDecision,
    OpenAIWebSearchResponse,
    validate_clean_response_payload,
)
from app.utils.text_utils import ends_with_urlish, parse_llm_json
from app.services.chat_history_manager import ChatHistoryManager
from datetime import datetime
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)
config = Config()
chat_history_manager = ChatHistoryManager()
OPENAI_CACHE_COMBINER_TEMPERATURE = 0.1
OPENAI_CACHE_COMBINER_MAX_TOKENS = 160
OPENAI_CACHE_COMBINER_MAX_RESPONSE_CHARS = 1600
OPENAI_COMBINABLE_ANSWER_MAX_TOKENS = 120
OPENAI_COMBINABLE_ANSWER_MAX_CHARS = 1200

BUGSY_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "BugsyPipelineResponse",
        "strict": True,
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
        "strict": True,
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


@dataclass(frozen=True)
class CachedAnswerForOpenAICombiner:
    query: str
    response_text: str
    cache_id: str
    score: float


@dataclass(frozen=True)
class CleanTranscriptionResult:
    response: Optional[OpenAICleanResponse]
    clean_retry: bool = False
    clean_repaired: bool = False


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
        self._clean_semaphore = asyncio.Semaphore(config.OPEN_AI_CLEAN_MAX_CONCURRENT)
        self._response_semaphore = asyncio.Semaphore(config.OPEN_AI_RESPONSE_MAX_CONCURRENT)
        self._web_search_semaphore = asyncio.Semaphore(config.OPEN_AI_WEB_MAX_CONCURRENT)

    def _span(self, perf_trace, name: str):
        if perf_trace is not None and getattr(perf_trace, "enabled", False):
            return perf_trace.span(name)
        return nullcontext()

    def _record_duration_ms(self, perf_trace, name: str, duration_ms: float, **metadata) -> None:
        if perf_trace is not None and getattr(perf_trace, "enabled", False):
            perf_trace.record_duration_ms(name, duration_ms, **metadata)

    def _openai_span_prefix(self, wait_span_name: str) -> str:
        if wait_span_name.endswith("_wait"):
            return wait_span_name[:-5]
        return wait_span_name

    async def _acquire(self, semaphore: asyncio.Semaphore, perf_trace, wait_span_name: str) -> None:
        with self._span(perf_trace, wait_span_name):
            await semaphore.acquire()

    async def _create_clean_completion(self, messages: list, perf_trace, span_name: str):
        await self._acquire(self._clean_semaphore, perf_trace, "openai_clean_wait")
        try:
            with self._span(perf_trace, span_name):
                return await self.client.chat.completions.create(
                    model=self.model,
                    response_format=BUGSY_RESPONSE_FORMAT,
                    messages=messages,
                )
        finally:
            self._clean_semaphore.release()

    def _parse_clean_completion(self, content: str | None, perf_trace, attempt: int) -> tuple[OpenAICleanResponse, bool]:
        if not content:
            raise CleanResponseValidationError("OpenAI clean response was empty")

        try:
            payload = json.loads(content)
        except json.JSONDecodeError as exc:
            raise CleanResponseValidationError(f"OpenAI clean response was not valid JSON: {exc}") from exc

        result, repaired_count = validate_clean_response_payload(payload)
        if repaired_count:
            logger.warning(
                "Repaired %s malformed classification item(s) in clean_transcription response attempt=%s",
                repaired_count,
                attempt,
            )
            if perf_trace is not None and getattr(perf_trace, "enabled", False):
                perf_trace.set_metadata(classification_repair_count=repaired_count)

        if perf_trace is not None and getattr(perf_trace, "enabled", False):
            perf_trace.set_metadata(clean_response_validated_attempt=attempt)

        return result, repaired_count > 0

    def _build_clean_retry_messages(
        self,
        messages: list,
        previous_content: str | None,
        validation_error: CleanResponseValidationError,
    ) -> list:
        error_text = " ".join(str(validation_error).split())[:1500]
        retry_instruction = (
            "Your previous BugsyPipelineResponse failed server-side validation. "
            "Return only a corrected JSON object that matches the JSON Schema and classification rules. "
            "Do not change the user's meaning. "
            f"Validation error: {error_text}"
        )
        retry_messages = list(messages)
        if previous_content:
            retry_messages.append({
                "role": "assistant",
                "content": previous_content[:3000],
            })
        retry_messages.append({
            "role": "user",
            "content": retry_instruction,
        })
        return retry_messages

    # 1. Non-streaming call (cleaning)

    async def clean_transcription(
        self,
        raw_text: str = "",
        chat_history: list = [],
        perf_trace=None,
    ) -> CleanTranscriptionResult:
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

        logger.debug(
            "\n===CHAT HISTORY===\n%s\nLATEST USER INPUT: %s\n===END===",
            history_str,
            raw_text.strip()
        )

        try:
            response = await self._create_clean_completion(
                messages,
                perf_trace,
                "openai_clean_request",
            )
            content = response.choices[0].message.content
            try:
                result, repaired = self._parse_clean_completion(content, perf_trace, attempt=1)
                return CleanTranscriptionResult(response=result, clean_repaired=repaired)
            except CleanResponseValidationError as first_error:
                logger.warning("Clean response validation failed; retrying once: %s", first_error)
                if perf_trace is not None and getattr(perf_trace, "enabled", False):
                    perf_trace.set_metadata(clean_response_validation_retry=True)

                retry_response = await self._create_clean_completion(
                    self._build_clean_retry_messages(messages, content, first_error),
                    perf_trace,
                    "openai_clean_retry_request",
                )
                retry_content = retry_response.choices[0].message.content
                try:
                    result, repaired = self._parse_clean_completion(retry_content, perf_trace, attempt=2)
                    return CleanTranscriptionResult(
                        response=result,
                        clean_retry=True,
                        clean_repaired=repaired,
                    )
                except CleanResponseValidationError as second_error:
                    logger.error("Clean response validation failed after retry: %s", second_error)
                    if perf_trace is not None and getattr(perf_trace, "enabled", False):
                        perf_trace.set_metadata(
                            clean_response_validation_failed=True,
                            clean_response_validation_error=" ".join(str(second_error).split())[:1000],
                        )
                    return CleanTranscriptionResult(response=None, clean_retry=True)

        except httpx.RequestError as e:
            logger.error(f"LLM server connection error: {e}")
        except httpx.HTTPStatusError as e:
            logger.error(f"LLM server returned error {e.response.status_code}: {e.response.text}")
        except Exception as e:
            logger.exception(f"Unexpected LLM error: {e}")

        return CleanTranscriptionResult(response=None)
    
        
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

        span_prefix = self._openai_span_prefix(wait_span_name)
        request_span_name = f"{span_prefix}_request"
        create_span_name = f"{span_prefix}_create_request"
        stream_read_span_name = f"{span_prefix}_stream_read"
        request_started_at = 0.0
        stream_read_ms = 0.0
        first_token_recorded = False
        first_token_span_name = f"{span_prefix}_first_token"

        await self._acquire(self._response_semaphore, perf_trace, wait_span_name)
        try:
            request_started_at = time.perf_counter()
            with self._span(perf_trace, create_span_name):
                stream = await self.client.chat.completions.create(
                    model=self.model,
                    temperature=temperature,
                    messages=messages,
                    stream=True,
                )

            stream_iter = stream.__aiter__()
            while True:
                read_started_at = time.perf_counter()
                try:
                    event = await stream_iter.__anext__()
                except StopAsyncIteration:
                    stream_read_ms += (time.perf_counter() - read_started_at) * 1000
                    break
                except Exception:
                    stream_read_ms += (time.perf_counter() - read_started_at) * 1000
                    raise

                stream_read_ms += (time.perf_counter() - read_started_at) * 1000
                delta = event.choices[0].delta
                if delta and delta.content:
                    if (
                        not first_token_recorded
                        and perf_trace is not None
                        and getattr(perf_trace, "enabled", False)
                    ):
                        perf_trace.record_duration_ms(
                            first_token_span_name,
                            (time.perf_counter() - request_started_at) * 1000,
                        )
                        first_token_recorded = True
                    yield delta.content
        finally:
            if request_started_at:
                self._record_duration_ms(
                    perf_trace,
                    request_span_name,
                    (time.perf_counter() - request_started_at) * 1000,
                )
                self._record_duration_ms(
                    perf_trace,
                    stream_read_span_name,
                    stream_read_ms,
                )
            self._response_semaphore.release()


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

    async def combine_cached_answers(
        self,
        raw_text: str,
        cached_answers: Sequence[CachedAnswerForOpenAICombiner],
        perf_trace=None,
    ) -> tuple[Optional[str], str]:
        if not config.MULTI_INTENT_CACHE_COMBINE_ENABLED:
            return None, "disabled"

        answers = list(cached_answers)
        if len(answers) < 2:
            return None, "not_multi"

        if len(answers) > config.MULTI_INTENT_CACHE_MAX_ITEMS:
            return None, "too_many_items"

        if any(not answer.response_text.strip() for answer in answers):
            return None, "empty_cached_answer"

        messages = self._build_cached_answer_combiner_messages(raw_text, answers)

        try:
            await self._acquire(self._response_semaphore, perf_trace, "openai_cache_combiner_wait")
            try:
                request_started_at = time.perf_counter()
                with self._span(perf_trace, "openai_cache_combiner_openai_request"):
                    response = await self.client.chat.completions.create(
                        model=self.model,
                        messages=messages,
                        temperature=OPENAI_CACHE_COMBINER_TEMPERATURE,
                        max_tokens=OPENAI_CACHE_COMBINER_MAX_TOKENS,
                    )
            finally:
                self._response_semaphore.release()

            text = response.choices[0].message.content
            if perf_trace is not None and getattr(perf_trace, "enabled", False):
                perf_trace.record_duration_ms(
                    "openai_cache_combiner_first_response",
                    (time.perf_counter() - request_started_at) * 1000,
                )
        except Exception:
            logger.exception("OpenAI cache combiner request failed")
            return None, "request_failed"

        if not isinstance(text, str):
            return None, "invalid_response"

        normalized = text.strip()
        if not normalized:
            return None, "empty_response"

        if normalized.upper() == "FALLBACK_OPENAI":
            return None, "model_fallback"

        if len(normalized) > OPENAI_CACHE_COMBINER_MAX_RESPONSE_CHARS:
            return None, "overlong_response"

        return normalized, "combined"

    def _build_cached_answer_combiner_messages(
        self,
        raw_text: str,
        cached_answers: Sequence[CachedAnswerForOpenAICombiner],
    ) -> list[dict]:
        answer_blocks = []
        for index, answer in enumerate(cached_answers, start=1):
            answer_blocks.append(f"{index}. {answer.response_text.strip()}")

        return [
            {
                "role": "system",
                "content": CACHE_COMBINER_SYSTEM_PROMPT.strip(),
            },
            {
                "role": "user",
                "content": CACHE_COMBINER_USER_PROMPT.format(
                    raw_text=raw_text.strip(),
                    answer_blocks=chr(10).join(answer_blocks),
                ).strip(),
            },
        ]

    async def generate_combinable_answer(
        self,
        response_text: str,
        perf_trace=None,
    ) -> tuple[Optional[str], str]:
        response_text = (response_text or "").strip()
        if not response_text:
            return None, "empty_response_text"

        messages = [
            {
                "role": "system",
                "content": COMBINABLE_ANSWER_SYSTEM_PROMPT.strip(),
            },
            {
                "role": "user",
                "content": COMBINABLE_ANSWER_USER_PROMPT.format(
                    response_text=response_text,
                ).strip(),
            },
        ]

        try:
            await self._acquire(self._response_semaphore, perf_trace, "openai_combinable_answer_wait")
            try:
                with self._span(perf_trace, "openai_combinable_answer_request"):
                    response = await self.client.chat.completions.create(
                        model=self.model,
                        messages=messages,
                        temperature=0.0,
                        max_tokens=OPENAI_COMBINABLE_ANSWER_MAX_TOKENS,
                    )
            finally:
                self._response_semaphore.release()
        except Exception:
            logger.exception("OpenAI combinable answer generation failed")
            return None, "request_failed"

        text = response.choices[0].message.content
        if not isinstance(text, str):
            return None, "invalid_response"

        normalized = text.strip().strip('"').strip("'").strip()
        if not normalized:
            return None, "empty_response"

        if len(normalized) > OPENAI_COMBINABLE_ANSWER_MAX_CHARS:
            return None, "overlong_response"

        return normalized, "generated"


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
            with self._span(perf_trace, "openai_web_search_request"):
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
        logger.debug("WEB SEARCH: %s", search_results)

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
            await self._acquire(self._clean_semaphore, perf_trace, "openai_agreement_wait")
            try:
                with self._span(perf_trace, "openai_agreement_request"):
                    resp = await self.client.chat.completions.create(
                        model=self.model,
                        response_format=AGREEMENT_RESPONSE_FORMAT,
                        messages=messages,
                    )
            finally:
                self._clean_semaphore.release()

            return OpenAIAgreementDecision(**json.loads(resp.choices[0].message.content))

        except Exception as e:
            logger.exception(f"Agreement classification failed: {e}")
            return None
