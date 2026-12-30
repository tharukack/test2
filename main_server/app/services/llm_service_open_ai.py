# app/services/llm_service.py
import asyncio
import httpx
import json
import logging
import time
from dataclasses import dataclass
from typing import Optional
from typing import AsyncGenerator
import re
from contextlib import nullcontext
from app.prompts.llm_prompts_open_ai import (
    AGREEMENT_PROMPT,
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

def _current_datetime_msg() -> dict[str, str]:
    """Build fresh Sydney date/time context for each OpenAI request."""
    return {
        "role": "system",
        "content": (
            "Current datetime (Australia/Sydney): "
            f'{datetime.now(ZoneInfo("Australia/Sydney"))}. '
            "Treat this as factual ground truth."
        ),
    }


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
        client: AsyncOpenAI | None = None,
        timeout: float = 60.0,
    ):
        self.model = model
        self.client = client if client is not None else AsyncOpenAI(api_key=config.OPEN_AI_KEY)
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

    def _usage_value(self, obj, key: str, default=0):
        if obj is None:
            return default
        if isinstance(obj, dict):
            return obj.get(key, default)
        return getattr(obj, key, default)

    def _normalise_usage_entry(
        self,
        *,
        phase: str,
        usage,
        prompt_cache_key: str,
    ) -> Optional[dict]:
        if usage is None:
            return None

        prompt_tokens = self._usage_value(usage, "prompt_tokens", None)
        completion_tokens = self._usage_value(usage, "completion_tokens", None)
        if prompt_tokens is None:
            prompt_tokens = self._usage_value(usage, "input_tokens", 0)
        if completion_tokens is None:
            completion_tokens = self._usage_value(usage, "output_tokens", 0)

        total_tokens = self._usage_value(usage, "total_tokens", 0)
        input_details = self._usage_value(usage, "prompt_tokens_details", None)
        if input_details is None:
            input_details = self._usage_value(usage, "input_tokens_details", None)
        output_details = self._usage_value(usage, "completion_tokens_details", None)
        if output_details is None:
            output_details = self._usage_value(usage, "output_tokens_details", None)

        cached_prompt_tokens = int(self._usage_value(input_details, "cached_tokens", 0) or 0)
        prompt_tokens = int(prompt_tokens or 0)
        completion_tokens = int(completion_tokens or 0)
        total_tokens = int(total_tokens or (prompt_tokens + completion_tokens))
        reasoning_tokens = int(self._usage_value(output_details, "reasoning_tokens", 0) or 0)
        accepted_prediction_tokens = int(self._usage_value(output_details, "accepted_prediction_tokens", 0) or 0)
        rejected_prediction_tokens = int(self._usage_value(output_details, "rejected_prediction_tokens", 0) or 0)

        return {
            "phase": phase,
            "model": self.model,
            "prompt_cache_key": prompt_cache_key,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "cached_prompt_tokens": cached_prompt_tokens,
            "uncached_prompt_tokens": max(0, prompt_tokens - cached_prompt_tokens),
            "reasoning_tokens": reasoning_tokens,
            "accepted_prediction_tokens": accepted_prediction_tokens,
            "rejected_prediction_tokens": rejected_prediction_tokens,
        }

    def _record_openai_usage(
        self,
        perf_trace,
        *,
        phase: str,
        usage,
        prompt_cache_key: str,
    ) -> None:
        if perf_trace is None or not getattr(perf_trace, "enabled", False):
            return

        entry = self._normalise_usage_entry(
            phase=phase,
            usage=usage,
            prompt_cache_key=prompt_cache_key,
        )
        if entry is None:
            return

        metadata = getattr(perf_trace, "metadata", {}) or {}
        entries = list(metadata.get("openai_token_usage") or [])
        entries.append(entry)

        perf_trace.set_metadata(
            openai_token_usage=entries,
            openai_prompt_tokens=sum(item.get("prompt_tokens", 0) for item in entries),
            openai_completion_tokens=sum(item.get("completion_tokens", 0) for item in entries),
            openai_total_tokens=sum(item.get("total_tokens", 0) for item in entries),
            openai_cached_prompt_tokens=sum(item.get("cached_prompt_tokens", 0) for item in entries),
            openai_uncached_prompt_tokens=sum(item.get("uncached_prompt_tokens", 0) for item in entries),
            openai_reasoning_tokens=sum(item.get("reasoning_tokens", 0) for item in entries),
        )

    def _openai_span_prefix(self, wait_span_name: str) -> str:
        if wait_span_name.endswith("_wait"):
            return wait_span_name[:-5]
        return wait_span_name

    async def _acquire(self, semaphore: asyncio.Semaphore, perf_trace, wait_span_name: str) -> None:
        with self._span(perf_trace, wait_span_name):
            await semaphore.acquire()

    async def _create_clean_completion(self, messages: list, perf_trace, span_name: str):
        prompt_cache_key = config.OPEN_AI_CLEAN_PROMPT_CACHE_KEY
        await self._acquire(self._clean_semaphore, perf_trace, "openai_clean_wait")
        try:
            with self._span(perf_trace, span_name):
                response = await self.client.chat.completions.create(
                    model=self.model,
                    response_format=BUGSY_RESPONSE_FORMAT,
                    messages=messages,
                    prompt_cache_key=prompt_cache_key,
                )
                self._record_openai_usage(
                    perf_trace,
                    phase=span_name,
                    usage=response.usage,
                    prompt_cache_key=prompt_cache_key,
                )
                return response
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
        memory_context: str = "",
        perf_trace=None,
    ) -> CleanTranscriptionResult:
        """
        Internal method to call openAI api.
        """
        messages=[
            {"role": "system", "content": CLEAN_PROMPT},
            _current_datetime_msg(),
            *chat_history,
            *([{"role": "system", "content": memory_context}] if memory_context else []),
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
        prompt_cache_key: str = "",
        memory_context: str = "",
    ) -> AsyncGenerator[str, None]:
        """
        Streams raw tokens from openai as they are generated.
        """

        messages=[
            {"role": "system", "content": prompt},
            _current_datetime_msg(),
            *([{"role": "system", "content": memory_context}] if memory_context else []),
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

        prompt_cache_key = prompt_cache_key or config.OPEN_AI_RESPONSE_PROMPT_CACHE_KEY

        await self._acquire(self._response_semaphore, perf_trace, wait_span_name)
        try:
            request_started_at = time.perf_counter()
            with self._span(perf_trace, create_span_name):
                stream = await self.client.chat.completions.create(
                    model=self.model,
                    temperature=temperature,
                    messages=messages,
                    stream=True,
                    stream_options={"include_usage": True},
                    prompt_cache_key=prompt_cache_key,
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
                event_usage = getattr(event, "usage", None)
                if event_usage is not None:
                    self._record_openai_usage(
                        perf_trace,
                        phase=request_span_name,
                        usage=event_usage,
                        prompt_cache_key=prompt_cache_key,
                    )

                choices = getattr(event, "choices", None) or []
                if not choices:
                    continue

                delta = choices[0].delta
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
        memory_context: str = "",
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
            prompt_cache_key=config.OPEN_AI_RESPONSE_PROMPT_CACHE_KEY,
            memory_context=memory_context,
        ):
            yield token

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
                        prompt_cache_key=config.OPEN_AI_COMBINABLE_ANSWER_PROMPT_CACHE_KEY,
                    )
                    self._record_openai_usage(
                        perf_trace,
                        phase="openai_combinable_answer_request",
                        usage=response.usage,
                        prompt_cache_key=config.OPEN_AI_COMBINABLE_ANSWER_PROMPT_CACHE_KEY,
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
        memory_context: str = "",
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
                    prompt_cache_key=config.OPEN_AI_WEB_SEARCH_PROMPT_CACHE_KEY,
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
                self._record_openai_usage(
                    perf_trace,
                    phase="openai_web_search_request",
                    usage=response.usage,
                    prompt_cache_key=config.OPEN_AI_WEB_SEARCH_PROMPT_CACHE_KEY,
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
            prompt_cache_key=config.OPEN_AI_WEB_RESPONSE_PROMPT_CACHE_KEY,
            memory_context=memory_context,
        ):
            yield token


    async def classify_agreement(
        self,
        user_reply: str,
        assistant_question: str = "",
        perf_trace=None,
    ) -> Optional[OpenAIAgreementDecision]:

        messages = [
            {"role": "system", "content": AGREEMENT_PROMPT},
            {"role": "user", "content": json.dumps({
                "assistant_question": assistant_question.strip(),
                "user_reply": user_reply.strip(),
            })},
        ]

        try:
            await self._acquire(self._clean_semaphore, perf_trace, "openai_agreement_wait")
            try:
                with self._span(perf_trace, "openai_agreement_request"):
                    resp = await self.client.chat.completions.create(
                        model=self.model,
                        response_format=AGREEMENT_RESPONSE_FORMAT,
                        messages=messages,
                        prompt_cache_key=config.OPEN_AI_AGREEMENT_PROMPT_CACHE_KEY,
                    )
                    self._record_openai_usage(
                        perf_trace,
                        phase="openai_agreement_request",
                        usage=resp.usage,
                        prompt_cache_key=config.OPEN_AI_AGREEMENT_PROMPT_CACHE_KEY,
                    )
            finally:
                self._clean_semaphore.release()

            return OpenAIAgreementDecision(**json.loads(resp.choices[0].message.content))

        except Exception as e:
            logger.warning("Agreement classification failed kind=%s", type(e).__name__)
            return None
