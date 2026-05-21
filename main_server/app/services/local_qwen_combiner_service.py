from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional, Sequence

from app.core.config import Config


logger = logging.getLogger(__name__)
config = Config()


@dataclass(frozen=True)
class CachedAnswerForCombiner:
    query: str
    response_text: str
    cache_id: str
    score: float


class LocalQwenCombinerService:
    def __init__(self, post_json: Optional[Callable[[dict], Awaitable[dict]]] = None):
        self._post_json = post_json

    async def combine_cached_answers(
        self,
        raw_text: str,
        cached_answers: Sequence[CachedAnswerForCombiner],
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

        logger.info(
            "Local Qwen combiner request raw_text=%r cached_answers=%s",
            raw_text,
            [
                {
                    "index": index,
                    "query": answer.query,
                    "response_text": answer.response_text,
                    "cache_id": answer.cache_id,
                    "score": round(answer.score, 4),
                }
                for index, answer in enumerate(answers, start=1)
            ],
        )

        payload = {
            "model": config.LOCAL_COMBINER_MODEL,
            "messages": self._build_messages(raw_text, answers),
            "chat_template_kwargs": {"enable_thinking": False},
            "temperature": config.LOCAL_COMBINER_TEMPERATURE,
            "max_tokens": config.LOCAL_COMBINER_MAX_TOKENS,
        }

        try:
            data = (
                await self._post_json(payload)
                if self._post_json is not None
                else await self._post_openai_compatible(payload)
            )
        except Exception:
            logger.exception("Local Qwen combiner request failed")
            return None, "request_failed"

        text = self._extract_text(data)
        if text is None:
            return None, "invalid_response"

        normalized = text.strip()
        if not normalized:
            return None, "empty_response"

        if normalized.upper() == "FALLBACK_OPENAI":
            return None, "model_fallback"

        if len(normalized) > config.LOCAL_COMBINER_MAX_RESPONSE_CHARS:
            return None, "overlong_response"

        logger.info("Local Qwen combiner response=%r", normalized)
        return normalized, "combined"

    def _build_messages(
        self,
        raw_text: str,
        cached_answers: Sequence[CachedAnswerForCombiner],
    ) -> list[dict]:
        answer_blocks = []
        answer_count = len(cached_answers)
        for index, answer in enumerate(cached_answers, start=1):
            answer_blocks.append(
                "\n".join([
                    f"{index}. User intent: {answer.query}",
                    f"Cached answer: {answer.response_text}",
                ])
            )

        return [
            {
                "role": "system",
                "content": (
                    "/no_think\n"
                    "Combine the cached HeartBug answers into one plain text reply. "
                    "Use every cached answer in the same order. Do not skip, merge away, or replace any answer. "
                    "Keep the original meaning and restrictions. "
                    "Do not add new facts. Do not use Markdown, bullets, bold text, or headings. "
                    "Remove closing support-offer sentences from cached answers. "
                    "If you cannot include every cached answer safely, output exactly FALLBACK_OPENAI."
                ),
            },
            {
                "role": "user",
                "content": "\n\n".join([
                    "/no_think",
                    f"Original user request: {raw_text}",
                    "Cached answers in user intent order:",
                    "\n\n".join(answer_blocks),
                    (
                        f"Return exactly {answer_count} plain text paragraph"
                        f"{'s' if answer_count != 1 else ''}, separated by blank lines. "
                        "Paragraph 1 must use cached answer 1. Paragraph 2 must use cached answer 2, "
                        "and continue this pattern for any later cached answers. Do not skip any cached answer. "
                        "Delete any closing sentence that only offers more help, including sentences that "
                        "start with 'If you want', 'Let me know', or mention 'any other questions'. "
                        "After deleting those repeated closings, add only this final sentence at the end "
                        "of the last paragraph: Let me know if you have any other questions."
                    ),
                ]),
            },
        ]

    async def _post_openai_compatible(self, payload: dict) -> dict:
        import httpx

        url = config.LOCAL_COMBINER_BASE_URL.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {config.LOCAL_COMBINER_API_KEY}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=config.LOCAL_COMBINER_TIMEOUT_S) as client:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            return response.json()

    def _extract_text(self, data: dict) -> Optional[str]:
        try:
            choices = data.get("choices") or []
            message = choices[0].get("message") or {}
            content = message.get("content")
        except (AttributeError, IndexError, TypeError):
            return None

        if not isinstance(content, str):
            return None

        return content
