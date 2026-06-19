from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional

from pydantic import BaseModel

from app.core.config import Config
from app.services.query_logger_service import QueryLoggerService
from app.services.semantic_response_cache_service import SemanticCacheCandidate
from app.services.small_talk_cache_service import SmallTalkCacheEntry


logger = logging.getLogger(__name__)
config = Config()

DB_WRITE_STREAM_KEY = "bugsy:db_write_events"
DB_WRITE_DEAD_STREAM_KEY = "bugsy:db_write_events:dead"
DB_WRITE_GROUP = "bugsy-db-writers"
DB_WRITE_BATCH_SIZE = 100
DB_WRITE_MAX_RETRIES = 3
DB_WRITE_PENDING_IDLE_MS = 60_000
DB_WRITE_CLAIM_BATCH_SIZE = 100

EVENT_TURN_CLEANED = "turn_cleaned"
EVENT_TURN_FINISHED = "turn_finished"
EVENT_OPENAI_TOKEN_USAGE = "openai_token_usage"
EVENT_MESSAGES_INSERT = "messages_insert"
EVENT_SEMANTIC_CACHE_HITS = "semantic_cache_hits"
EVENT_SEMANTIC_CACHE_SAVE = "semantic_cache_save"
EVENT_SMALL_TALK_CACHE_HITS = "small_talk_cache_hits"
EVENT_SMALL_TALK_CACHE_SAVE = "small_talk_cache_save"


Fallback = Callable[[], Awaitable[Any]]


class DbWriteEventPublisher:
    def __init__(self, logger_db: QueryLoggerService):
        self._redis = None
        self._logger_db = logger_db
        self._background_tasks: set[asyncio.Task] = set()

    def set_client(self, redis_client) -> None:
        self._redis = redis_client

    def _span(self, perf_trace, name: str, **metadata: Any):
        if perf_trace is not None and getattr(perf_trace, "enabled", False):
            return perf_trace.span(name, **metadata)
        return nullcontext()

    def _track_background_task(self, task: asyncio.Task) -> None:
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        task.add_done_callback(self._log_background_task_error)

    def _log_background_task_error(self, task: asyncio.Task) -> None:
        if task.cancelled():
            return
        try:
            task.result()
        except Exception:
            logger.exception("Background DB write event task failed")

    async def drain_background_tasks(self) -> None:
        while self._background_tasks:
            tasks = tuple(self._background_tasks)
            await asyncio.gather(*tasks, return_exceptions=True)

    def _json_safe(self, value: Any) -> Any:
        if isinstance(value, uuid.UUID):
            return str(value)
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, BaseModel):
            return value.model_dump()
        if hasattr(value, "item") and callable(value.item):
            return value.item()
        if isinstance(value, (list, tuple)):
            return [self._json_safe(item) for item in value]
        if isinstance(value, dict):
            return {str(key): self._json_safe(item) for key, item in value.items()}
        return value

    def _openai_usage_payload_from_trace(self, perf_trace) -> dict[str, Any]:
        metadata = getattr(perf_trace, "metadata", {}) or {}
        return {
            "openai_prompt_tokens": int(metadata.get("openai_prompt_tokens") or 0),
            "openai_completion_tokens": int(metadata.get("openai_completion_tokens") or 0),
            "openai_total_tokens": int(metadata.get("openai_total_tokens") or 0),
            "openai_cached_prompt_tokens": int(metadata.get("openai_cached_prompt_tokens") or 0),
            "openai_uncached_prompt_tokens": int(metadata.get("openai_uncached_prompt_tokens") or 0),
            "openai_reasoning_tokens": int(metadata.get("openai_reasoning_tokens") or 0),
            "openai_token_usage": metadata.get("openai_token_usage") or [],
        }

    async def _enqueue(
        self,
        *,
        event_type: str,
        payload: dict[str, Any],
        span_name: str,
        perf_trace=None,
        fallback: Optional[Fallback] = None,
    ) -> bool:
        if self._redis is None:
            logger.error("DB write event Redis client is not initialized; running fallback event_type=%s", event_type)
            if fallback is not None:
                await fallback()
            return False

        event = {
            "event_id": str(uuid.uuid4()),
            "event_type": event_type,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "payload": self._json_safe(payload),
        }

        try:
            with self._span(perf_trace, span_name, event_type=event_type):
                await self._redis.xadd(
                    DB_WRITE_STREAM_KEY,
                    {
                        "event_type": event_type,
                        "payload": json.dumps(event, separators=(",", ":"), ensure_ascii=False),
                    },
                )
            return True
        except Exception:
            logger.exception("DB write event enqueue failed; running sync fallback event_type=%s", event_type)
            if fallback is not None:
                await fallback()
            return False

    async def save_cleaning_and_classification(
        self,
        *,
        turn_id: uuid.UUID,
        cleaned_list: list[str],
        normalized_list: list[str],
        is_small_talk: bool,
        needs_web_search: bool,
        calming_response: str,
        small_talk_response: str,
        classification: Optional[list[dict]] = None,
        clean_retry: bool = False,
        clean_repaired: bool = False,
        clean_reask: bool = False,
        perf_trace=None,
    ):
        norm_pairs = self._logger_db.build_norm_pairs(normalized_list or [])

        async def fallback():
            await self._logger_db.save_cleaning_and_classification(
                turn_id=turn_id,
                cleaned_list=cleaned_list,
                normalized_list=normalized_list,
                is_small_talk=is_small_talk,
                needs_web_search=needs_web_search,
                calming_response=calming_response,
                small_talk_response=small_talk_response,
                classification=classification,
                clean_retry=clean_retry,
                clean_repaired=clean_repaired,
                clean_reask=clean_reask,
                perf_trace=perf_trace,
            )

        payload = {
            "turn_id": turn_id,
            "cleaned_list": cleaned_list or [],
            "normalized_list": normalized_list or [],
            "is_small_talk": is_small_talk,
            "needs_web_search": needs_web_search,
            "calming_response": calming_response or "",
            "small_talk_response": small_talk_response or "",
            "classification": classification,
            "clean_retry": clean_retry,
            "clean_repaired": clean_repaired,
            "clean_reask": clean_reask,
        }

        async def enqueue_in_background() -> None:
            await self._enqueue(
                event_type=EVENT_TURN_CLEANED,
                payload=payload,
                span_name="db_event_enqueue_cleaning",
                perf_trace=None,
                fallback=fallback,
            )

        with self._span(perf_trace, "db_event_enqueue_cleaning_submit", event_type=EVENT_TURN_CLEANED):
            task = asyncio.create_task(enqueue_in_background())
            self._track_background_task(task)
        return norm_pairs

    async def finish_turn(
        self,
        *,
        turn_id: uuid.UUID,
        llm_response: str,
        kb_item_ids: Optional[list[str]] = None,
        status: str = "completed",
        semantic_cache_hit: bool = False,
        semantic_cache_id: Optional[uuid.UUID] = None,
        semantic_cache_score: Optional[float] = None,
        semantic_cache_mode: Optional[str] = None,
        semantic_cache_ids: Optional[list[uuid.UUID]] = None,
        semantic_cache_combiner_model: Optional[str] = None,
        small_talk_cache_hit: bool = False,
        small_talk_cache_id: Optional[uuid.UUID] = None,
        small_talk_cache_score: Optional[float] = None,
        response_source: Optional[str] = None,
        openai_prompt_tokens: Optional[int] = None,
        openai_completion_tokens: Optional[int] = None,
        openai_total_tokens: Optional[int] = None,
        openai_cached_prompt_tokens: Optional[int] = None,
        openai_uncached_prompt_tokens: Optional[int] = None,
        openai_reasoning_tokens: Optional[int] = None,
        openai_token_usage: Optional[list[dict[str, Any]]] = None,
        perf_trace=None,
    ) -> None:
        usage_payload = self._openai_usage_payload_from_trace(perf_trace)
        if openai_prompt_tokens is not None:
            usage_payload["openai_prompt_tokens"] = int(openai_prompt_tokens or 0)
        if openai_completion_tokens is not None:
            usage_payload["openai_completion_tokens"] = int(openai_completion_tokens or 0)
        if openai_total_tokens is not None:
            usage_payload["openai_total_tokens"] = int(openai_total_tokens or 0)
        if openai_cached_prompt_tokens is not None:
            usage_payload["openai_cached_prompt_tokens"] = int(openai_cached_prompt_tokens or 0)
        if openai_uncached_prompt_tokens is not None:
            usage_payload["openai_uncached_prompt_tokens"] = int(openai_uncached_prompt_tokens or 0)
        if openai_reasoning_tokens is not None:
            usage_payload["openai_reasoning_tokens"] = int(openai_reasoning_tokens or 0)
        if openai_token_usage is not None:
            usage_payload["openai_token_usage"] = openai_token_usage

        async def fallback():
            await self._logger_db.finish_turn(
                turn_id=turn_id,
                llm_response=llm_response,
                kb_item_ids=kb_item_ids,
                status=status,
                semantic_cache_hit=semantic_cache_hit,
                semantic_cache_id=semantic_cache_id,
                semantic_cache_score=semantic_cache_score,
                semantic_cache_mode=semantic_cache_mode,
                semantic_cache_ids=semantic_cache_ids,
                semantic_cache_combiner_model=semantic_cache_combiner_model,
                small_talk_cache_hit=small_talk_cache_hit,
                small_talk_cache_id=small_talk_cache_id,
                small_talk_cache_score=small_talk_cache_score,
                response_source=response_source,
                **usage_payload,
                perf_trace=perf_trace,
            )

        await self._enqueue(
            event_type=EVENT_TURN_FINISHED,
            payload={
                "turn_id": turn_id,
                "llm_response": llm_response or "",
                "kb_item_ids": kb_item_ids,
                "status": status,
                "semantic_cache_hit": semantic_cache_hit,
                "semantic_cache_id": semantic_cache_id,
                "semantic_cache_score": semantic_cache_score,
                "semantic_cache_mode": semantic_cache_mode,
                "semantic_cache_ids": semantic_cache_ids,
                "semantic_cache_combiner_model": semantic_cache_combiner_model,
                "small_talk_cache_hit": small_talk_cache_hit,
                "small_talk_cache_id": small_talk_cache_id,
                "small_talk_cache_score": small_talk_cache_score,
                "response_source": response_source,
                **usage_payload,
            },
            span_name="db_event_enqueue_finish_turn",
            perf_trace=perf_trace,
            fallback=fallback,
        )

    async def update_openai_token_usage(
        self,
        *,
        turn_id: uuid.UUID,
        perf_trace=None,
    ) -> None:
        usage_payload = self._openai_usage_payload_from_trace(perf_trace)

        async def fallback():
            await self._logger_db.update_openai_token_usage(
                turn_id=turn_id,
                **usage_payload,
                perf_trace=perf_trace,
            )

        await self._enqueue(
            event_type=EVENT_OPENAI_TOKEN_USAGE,
            payload={
                "turn_id": turn_id,
                **usage_payload,
            },
            span_name="db_event_enqueue_openai_token_usage",
            perf_trace=perf_trace,
            fallback=fallback,
        )

    async def add_message(
        self,
        *,
        session_id: uuid.UUID,
        patient_id: str,
        role: str,
        text: str,
        turn_id: Optional[uuid.UUID] = None,
        synced_with_hb: bool = False,
        message_id: Optional[uuid.UUID] = None,
    ) -> uuid.UUID:
        message_id = message_id or uuid.uuid4()
        await self.add_messages([{
            "message_id": message_id,
            "session_id": session_id,
            "turn_id": turn_id,
            "patient_id": patient_id,
            "role": role,
            "text": text,
            "synced_with_hb": synced_with_hb,
        }])
        return message_id

    async def add_messages(self, messages: list[dict[str, Any]]) -> None:
        if not messages:
            return

        safe_messages = []
        for message in messages:
            safe = dict(message)
            safe["message_id"] = safe.get("message_id") or uuid.uuid4()
            safe_messages.append(safe)

        async def fallback():
            await self._logger_db.add_messages(safe_messages)

        await self._enqueue(
            event_type=EVENT_MESSAGES_INSERT,
            payload={"messages": safe_messages},
            span_name="db_event_enqueue_messages",
            fallback=fallback,
        )

    async def mark_semantic_cache_hits(
        self,
        cache_ids: list[uuid.UUID],
        *,
        fallback: Optional[Fallback] = None,
        perf_trace=None,
    ) -> None:
        if not cache_ids:
            return

        await self._enqueue(
            event_type=EVENT_SEMANTIC_CACHE_HITS,
            payload={"cache_ids": cache_ids},
            span_name="db_event_enqueue_cache",
            perf_trace=perf_trace,
            fallback=fallback,
        )

    async def mark_small_talk_cache_hits(
        self,
        cache_ids: list[uuid.UUID],
        *,
        fallback: Optional[Fallback] = None,
        perf_trace=None,
    ) -> None:
        if not cache_ids:
            return

        await self._enqueue(
            event_type=EVENT_SMALL_TALK_CACHE_HITS,
            payload={"cache_ids": cache_ids},
            span_name="db_event_enqueue_small_talk_cache",
            perf_trace=perf_trace,
            fallback=fallback,
        )

    async def save_small_talk_cache_entries(
        self,
        entries: list[SmallTalkCacheEntry],
        *,
        fallback: Optional[Fallback] = None,
        perf_trace=None,
    ) -> bool:
        safe_entries: list[dict[str, Any]] = []
        for entry in entries or []:
            if not entry.embedding:
                logger.warning(
                    "Small-talk cache save skipped entry with no embedding normalized_query=%r",
                    entry.normalized_query,
                )
                continue

            item = entry.classification
            expires_at = entry.expires_at or (
                datetime.now(timezone.utc) + timedelta(days=config.SMALL_TALK_CACHE_TTL_DAYS)
            )
            query_hash = entry.query_hash or small_talk_cache_query_hash(
                normalized_query=entry.normalized_query,
                small_talk_type=entry.small_talk_type,
            )
            safe_entries.append({
                "cache_id": entry.cache_id or uuid.uuid4(),
                "query_text": entry.query_text,
                "normalized_query": entry.normalized_query,
                "normalized_query_hash": query_hash,
                "response_text": entry.response_text,
                "embedding": entry.embedding,
                "small_talk_type": entry.small_talk_type,
                "intent": item.intent,
                "category": item.category,
                "subcategory": item.subcategory or "",
                "embedding_model": config.EMBEDDING_MODEL,
                "cache_version": config.SMALL_TALK_CACHE_VERSION,
                "prompt_version": config.SMALL_TALK_CACHE_PROMPT_VERSION,
                "expires_at": expires_at,
            })

        if not safe_entries:
            return False

        return await self._enqueue(
            event_type=EVENT_SMALL_TALK_CACHE_SAVE,
            payload={"entries": safe_entries},
            span_name="db_event_enqueue_small_talk_cache",
            perf_trace=perf_trace,
            fallback=fallback,
        )

    async def save_semantic_cache(
        self,
        *,
        candidate: Optional[SemanticCacheCandidate],
        response_text: str,
        combinable_answer: Optional[str] = None,
        kb_item_ids: Optional[list[str]] = None,
        fallback: Optional[Fallback] = None,
        perf_trace=None,
    ) -> bool:
        if candidate is None:
            logger.info("Semantic cache save skipped: missing candidate")
            return False

        if not config.SEMANTIC_CACHE_ENABLED:
            logger.info("Semantic cache save skipped: semantic cache disabled")
            return False

        response_text = (response_text or "").strip()
        if not response_text:
            logger.info(
                "Semantic cache save skipped: empty response normalized_query=%r",
                candidate.normalized_query,
            )
            return False

        if not candidate.embedding:
            logger.warning("Semantic cache save event skipped queue because candidate has no embedding; running fallback")
            if fallback is not None:
                await fallback()
            return False

        item = candidate.classification
        expires_at = datetime.now(timezone.utc) + timedelta(days=config.SEMANTIC_CACHE_TTL_DAYS)
        query_hash = semantic_cache_query_hash(
            normalized_query=candidate.normalized_query,
            intent=item.intent,
            category=item.category,
            subcategory=item.subcategory or "",
        )

        queued = await self._enqueue(
            event_type=EVENT_SEMANTIC_CACHE_SAVE,
            payload={
                "cache_id": uuid.uuid4(),
                "normalized_query": candidate.normalized_query,
                "normalized_query_hash": query_hash,
                "final_response_text": response_text,
                "combinable_answer": (combinable_answer or "").strip() or None,
                "embedding": candidate.embedding,
                "intent": item.intent,
                "category": item.category,
                "subcategory": item.subcategory or "",
                "kb_item_ids": kb_item_ids,
                "embedding_model": config.EMBEDDING_MODEL,
                "cache_version": config.SEMANTIC_CACHE_VERSION,
                "prompt_version": config.SEMANTIC_CACHE_PROMPT_VERSION,
                "kb_version": config.SEMANTIC_CACHE_KB_VERSION,
                "expires_at": expires_at,
            },
            span_name="db_event_enqueue_cache",
            perf_trace=perf_trace,
            fallback=fallback,
        )
        if queued:
            logger.info(
                "Semantic cache save event queued normalized_query=%r intent=%s category=%s subcategory=%s combinable=%s",
                candidate.normalized_query,
                item.intent,
                item.category,
                item.subcategory,
                bool((combinable_answer or "").strip()),
            )
        return queued


def semantic_cache_query_hash(
    *,
    normalized_query: str,
    intent: str,
    category: str,
    subcategory: str,
) -> str:
    raw = "|".join([
        config.SEMANTIC_CACHE_VERSION,
        config.SEMANTIC_CACHE_PROMPT_VERSION,
        config.SEMANTIC_CACHE_KB_VERSION,
        config.EMBEDDING_MODEL,
        intent or "",
        category or "",
        subcategory or "",
        normalized_query or "",
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def small_talk_cache_query_hash(
    *,
    normalized_query: str,
    small_talk_type: str,
) -> str:
    raw = "|".join([
        config.SMALL_TALK_CACHE_VERSION,
        config.SMALL_TALK_CACHE_PROMPT_VERSION,
        config.EMBEDDING_MODEL,
        small_talk_type,
        normalized_query,
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def vector_literal(embedding: list[float]) -> str:
    return "[" + ",".join(f"{float(value):.8f}" for value in embedding) + "]"
