from __future__ import annotations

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
EVENT_MESSAGES_INSERT = "messages_insert"
EVENT_SEMANTIC_CACHE_HITS = "semantic_cache_hits"
EVENT_SEMANTIC_CACHE_SAVE = "semantic_cache_save"


Fallback = Callable[[], Awaitable[Any]]


class DbWriteEventPublisher:
    def __init__(self, logger_db: QueryLoggerService):
        self._redis = None
        self._logger_db = logger_db

    def set_client(self, redis_client) -> None:
        self._redis = redis_client

    def _span(self, perf_trace, name: str, **metadata: Any):
        if perf_trace is not None and getattr(perf_trace, "enabled", False):
            return perf_trace.span(name, **metadata)
        return nullcontext()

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
                perf_trace=perf_trace,
            )

        await self._enqueue(
            event_type=EVENT_TURN_CLEANED,
            payload={
                "turn_id": turn_id,
                "cleaned_list": cleaned_list or [],
                "normalized_list": normalized_list or [],
                "is_small_talk": is_small_talk,
                "needs_web_search": needs_web_search,
                "calming_response": calming_response or "",
                "small_talk_response": small_talk_response or "",
                "classification": classification,
            },
            span_name="db_event_enqueue_cleaning",
            perf_trace=perf_trace,
            fallback=fallback,
        )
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
        perf_trace=None,
    ) -> None:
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
            },
            span_name="db_event_enqueue_finish_turn",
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


def vector_literal(embedding: list[float]) -> str:
    return "[" + ",".join(f"{float(value):.8f}" for value in embedding) + "]"
