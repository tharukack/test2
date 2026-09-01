from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import uuid
from datetime import datetime
from typing import Any

import redis.asyncio as redis
from redis.exceptions import ResponseError

from app.core.config import Config
from app.core.logging_config import setup_logging
from app.db.pool import get_pool, init_pool
from app.services.db_write_event_service import (
    DB_WRITE_BATCH_SIZE,
    DB_WRITE_CLAIM_BATCH_SIZE,
    DB_WRITE_DEAD_STREAM_KEY,
    DB_WRITE_GROUP,
    DB_WRITE_MAX_RETRIES,
    DB_WRITE_PENDING_IDLE_MS,
    DB_WRITE_STREAM_KEY,
    EVENT_MESSAGES_INSERT,
    EVENT_OPENAI_TOKEN_USAGE,
    EVENT_SEMANTIC_CACHE_HITS,
    EVENT_SEMANTIC_CACHE_SAVE,
    EVENT_SMALL_TALK_CACHE_HITS,
    EVENT_SMALL_TALK_CACHE_SAVE,
    EVENT_TURN_CLEANED,
    EVENT_TURN_FINISHED,
    vector_literal,
)
from app.services.query_logger_service import QueryLoggerService
from app.services.memory_service import enqueue_completed_turn_conn


setup_logging()
logger = logging.getLogger(__name__)
config = Config()


class DbWriteWorker:
    def __init__(self):
        self.consumer_name = f"{socket.gethostname()}-{os.getpid()}"
        self.flush_ms = config.DB_WRITE_FLUSH_MS
        self.logger_db = QueryLoggerService()
        self.redis = redis.Redis(
            host=config.DB_WRITE_REDIS_HOST,
            port=config.DB_WRITE_REDIS_PORT,
            decode_responses=True,
        )

    async def start(self) -> None:
        await init_pool()
        await self._wait_for_redis()
        await self._ensure_group()
        logger.info(
            "DB writer started stream=%s group=%s consumer=%s batch_size=%s flush_ms=%s",
            DB_WRITE_STREAM_KEY,
            DB_WRITE_GROUP,
            self.consumer_name,
            DB_WRITE_BATCH_SIZE,
            self.flush_ms,
        )
        await self._run_loop()

    async def _wait_for_redis(self) -> None:
        while True:
            try:
                await self.redis.ping()
                return
            except Exception as exc:
                logger.warning("DB writer Redis unavailable; retrying in 5s error=%s", exc)
                await asyncio.sleep(5)

    async def _ensure_group(self) -> None:
        try:
            await self.redis.xgroup_create(
                DB_WRITE_STREAM_KEY,
                DB_WRITE_GROUP,
                id="0",
                mkstream=True,
            )
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def _run_loop(self) -> None:
        while True:
            pending = await self._claim_pending()
            if pending:
                await self._process_batch(pending)
                continue

            batch = await self._read_batch()
            if batch:
                await self._process_batch(batch)

    async def _read_batch(self) -> list[tuple[str, dict[str, str]]]:
        batch: list[tuple[str, dict[str, str]]] = []
        batch_started = None

        while len(batch) < DB_WRITE_BATCH_SIZE:
            block_ms = self.flush_ms
            if batch_started is not None:
                elapsed_ms = int((asyncio.get_running_loop().time() - batch_started) * 1000)
                block_ms = max(1, self.flush_ms - elapsed_ms)
                if block_ms <= 1:
                    break

            streams = await self.redis.xreadgroup(
                DB_WRITE_GROUP,
                self.consumer_name,
                {DB_WRITE_STREAM_KEY: ">"},
                count=DB_WRITE_BATCH_SIZE - len(batch),
                block=block_ms,
            )
            if not streams:
                break

            if batch_started is None:
                batch_started = asyncio.get_running_loop().time()

            for _, messages in streams:
                batch.extend(messages)

        return batch

    async def _claim_pending(self) -> list[tuple[str, dict[str, str]]]:
        try:
            result = await self.redis.xautoclaim(
                DB_WRITE_STREAM_KEY,
                DB_WRITE_GROUP,
                self.consumer_name,
                min_idle_time=DB_WRITE_PENDING_IDLE_MS,
                start_id="0-0",
                count=DB_WRITE_CLAIM_BATCH_SIZE,
            )
        except ResponseError:
            return []

        if not result:
            return []

        messages = result[1] if len(result) > 1 else []
        return messages or []

    async def _process_batch(self, messages: list[tuple[str, dict[str, str]]]) -> None:
        events = []
        for message_id, fields in messages:
            try:
                events.append((message_id, json.loads(fields["payload"])))
            except Exception as exc:
                await self._dead_letter(message_id, fields, exc)

        if not events:
            return

        try:
            started = asyncio.get_running_loop().time()
            await self._write_events_transaction(events)
            elapsed_ms = (asyncio.get_running_loop().time() - started) * 1000
            await self.redis.xack(DB_WRITE_STREAM_KEY, DB_WRITE_GROUP, *[message_id for message_id, _ in events])
            logger.info(
                "DB writer flushed batch size=%s elapsed_ms=%.1f event_types=%s",
                len(events),
                elapsed_ms,
                self._event_type_counts(events),
            )
        except Exception:
            logger.exception("DB writer batch failed; retrying events individually size=%s", len(events))
            for message_id, event in events:
                await self._process_single(message_id, event)

    async def _process_single(self, message_id: str, event: dict[str, Any]) -> None:
        try:
            await self._write_events_transaction([(message_id, event)])
            await self.redis.xack(DB_WRITE_STREAM_KEY, DB_WRITE_GROUP, message_id)
        except Exception as exc:
            retry_count = await self._increment_retry(message_id)
            logger.exception(
                "DB writer event failed message_id=%s retry=%s event_type=%s",
                message_id,
                retry_count,
                event.get("event_type"),
            )
            if retry_count >= DB_WRITE_MAX_RETRIES:
                await self._dead_letter(message_id, {"payload": json.dumps(event)}, exc)

    async def _increment_retry(self, message_id: str) -> int:
        key = f"{DB_WRITE_STREAM_KEY}:retry:{message_id}"
        retry_count = await self.redis.incr(key)
        await self.redis.expire(key, 86_400)
        return int(retry_count)

    async def _dead_letter(self, message_id: str, fields: dict[str, str], exc: Exception) -> None:
        await self.redis.xadd(
            DB_WRITE_DEAD_STREAM_KEY,
            {
                "original_id": message_id,
                "error": repr(exc),
                "payload": fields.get("payload", ""),
                "failed_at": datetime.utcnow().isoformat(),
            },
        )
        await self.redis.xack(DB_WRITE_STREAM_KEY, DB_WRITE_GROUP, message_id)
        logger.error("DB writer moved event to dead letter message_id=%s error=%r", message_id, exc)

    async def _write_events_transaction(self, events: list[tuple[str, dict[str, Any]]]) -> None:
        pool = await get_pool()
        async with pool.acquire() as conn:
            async with conn.transaction():
                for _, event in events:
                    await self._apply_event(conn, event)

    async def _apply_event(self, conn, event: dict[str, Any]) -> None:
        event_type = event.get("event_type")
        payload = event.get("payload") or {}

        if event_type == EVENT_TURN_CLEANED:
            await self.logger_db._save_cleaning_and_classification_conn(
                conn,
                turn_id=uuid.UUID(payload["turn_id"]),
                cleaned_list=payload.get("cleaned_list") or [],
                normalized_list=payload.get("normalized_list") or [],
                is_small_talk=bool(payload.get("is_small_talk", False)),
                needs_web_search=bool(payload.get("needs_web_search", False)),
                calming_response=payload.get("calming_response") or "",
                small_talk_response=payload.get("small_talk_response") or "",
                classification=payload.get("classification"),
                clean_retry=bool(payload.get("clean_retry", False)),
                clean_repaired=bool(payload.get("clean_repaired", False)),
                clean_reask=bool(payload.get("clean_reask", False)),
            )
            return

        if event_type == EVENT_TURN_FINISHED:
            await self.logger_db._finish_turn_conn(
                conn,
                turn_id=uuid.UUID(payload["turn_id"]),
                llm_response=payload.get("llm_response") or "",
                kb_item_ids=payload.get("kb_item_ids"),
                status=payload.get("status") or "completed",
                semantic_cache_hit=bool(payload.get("semantic_cache_hit", False)),
                semantic_cache_id=uuid.UUID(payload["semantic_cache_id"]) if payload.get("semantic_cache_id") else None,
                semantic_cache_score=payload.get("semantic_cache_score"),
                semantic_cache_mode=payload.get("semantic_cache_mode"),
                semantic_cache_ids=[
                    uuid.UUID(str(cache_id))
                    for cache_id in payload.get("semantic_cache_ids") or []
                ],
                semantic_cache_combiner_model=payload.get("semantic_cache_combiner_model"),
                small_talk_cache_hit=bool(payload.get("small_talk_cache_hit", False)),
                small_talk_cache_id=uuid.UUID(payload["small_talk_cache_id"]) if payload.get("small_talk_cache_id") else None,
                small_talk_cache_score=payload.get("small_talk_cache_score"),
                response_source=payload.get("response_source"),
                openai_prompt_tokens=int(payload.get("openai_prompt_tokens") or 0),
                openai_completion_tokens=int(payload.get("openai_completion_tokens") or 0),
                openai_total_tokens=int(payload.get("openai_total_tokens") or 0),
                openai_cached_prompt_tokens=int(payload.get("openai_cached_prompt_tokens") or 0),
                openai_uncached_prompt_tokens=int(payload.get("openai_uncached_prompt_tokens") or 0),
                openai_reasoning_tokens=int(payload.get("openai_reasoning_tokens") or 0),
                openai_token_usage=payload.get("openai_token_usage") or [],
            )
            await enqueue_completed_turn_conn(conn, uuid.UUID(payload["turn_id"]))
            return

        if event_type == EVENT_OPENAI_TOKEN_USAGE:
            await self.logger_db._update_openai_token_usage_conn(
                conn,
                turn_id=uuid.UUID(payload["turn_id"]),
                openai_prompt_tokens=int(payload.get("openai_prompt_tokens") or 0),
                openai_completion_tokens=int(payload.get("openai_completion_tokens") or 0),
                openai_total_tokens=int(payload.get("openai_total_tokens") or 0),
                openai_cached_prompt_tokens=int(payload.get("openai_cached_prompt_tokens") or 0),
                openai_uncached_prompt_tokens=int(payload.get("openai_uncached_prompt_tokens") or 0),
                openai_reasoning_tokens=int(payload.get("openai_reasoning_tokens") or 0),
                openai_token_usage=payload.get("openai_token_usage") or [],
            )
            return

        if event_type == EVENT_MESSAGES_INSERT:
            await self.logger_db._add_messages_conn(conn, payload.get("messages") or [])
            return

        if event_type == EVENT_SEMANTIC_CACHE_HITS:
            cache_ids = [uuid.UUID(str(cache_id)) for cache_id in payload.get("cache_ids") or []]
            if cache_ids:
                await conn.execute("""
                    UPDATE semantic_response_cache
                    SET hit_count = hit_count + 1,
                        last_hit_at = NOW(),
                        updated_at = NOW()
                    WHERE cache_id = ANY($1::uuid[])
                """, cache_ids)
            return

        if event_type == EVENT_SEMANTIC_CACHE_SAVE:
            await self._save_semantic_cache(conn, payload)
            return

        if event_type == EVENT_SMALL_TALK_CACHE_HITS:
            cache_ids = [uuid.UUID(str(cache_id)) for cache_id in payload.get("cache_ids") or []]
            if cache_ids:
                await conn.execute("""
                    UPDATE small_talk_response_cache
                    SET hit_count = hit_count + 1,
                        last_hit_at = NOW(),
                        updated_at = NOW()
                    WHERE cache_id = ANY($1::uuid[])
                """, cache_ids)
            return

        if event_type == EVENT_SMALL_TALK_CACHE_SAVE:
            await self._save_small_talk_cache(conn, payload)
            return

        raise ValueError(f"Unknown DB write event type: {event_type}")

    async def _save_semantic_cache(self, conn, payload: dict[str, Any]) -> None:
        await conn.fetchrow("""
            INSERT INTO semantic_response_cache (
                cache_id,
                normalized_query,
                normalized_query_hash,
                final_response_text,
                combinable_answer,
                embedding,
                intent,
                category,
                subcategory,
                kb_item_ids,
                embedding_model,
                cache_version,
                prompt_version,
                kb_version,
                active,
                expires_at,
                updated_at
            )
            VALUES (
                $1,$2,$3,$4,$5,$6::vector,$7,$8,$9,$10::jsonb,$11,$12,$13,$14,TRUE,$15,NOW()
            )
            ON CONFLICT (
                normalized_query_hash,
                intent,
                category,
                subcategory,
                embedding_model,
                cache_version,
                prompt_version,
                kb_version
            )
            DO UPDATE SET
                normalized_query = EXCLUDED.normalized_query,
                final_response_text = EXCLUDED.final_response_text,
                combinable_answer = COALESCE(
                    EXCLUDED.combinable_answer,
                    semantic_response_cache.combinable_answer
                ),
                embedding = EXCLUDED.embedding,
                kb_item_ids = EXCLUDED.kb_item_ids,
                active = TRUE,
                expires_at = EXCLUDED.expires_at,
                updated_at = NOW()
            RETURNING cache_id
        """,
        uuid.UUID(payload["cache_id"]),
        payload["normalized_query"],
        payload["normalized_query_hash"],
        payload["final_response_text"],
        payload.get("combinable_answer"),
        vector_literal(payload["embedding"]),
        payload["intent"],
        payload["category"],
        payload.get("subcategory") or "",
        payload.get("kb_item_ids"),
        payload["embedding_model"],
        payload["cache_version"],
        payload["prompt_version"],
        payload["kb_version"],
        datetime.fromisoformat(payload["expires_at"]),
        )

    async def _save_small_talk_cache(self, conn, payload: dict[str, Any]) -> None:
        for entry in payload.get("entries") or []:
            await conn.fetchrow("""
                INSERT INTO small_talk_response_cache (
                    cache_id,
                    query_text,
                    normalized_query,
                    normalized_query_hash,
                    response_text,
                    embedding,
                    small_talk_type,
                    intent,
                    category,
                    subcategory,
                    embedding_model,
                    cache_version,
                    prompt_version,
                    active,
                    expires_at,
                    updated_at
                )
                VALUES (
                    $1,$2,$3,$4,$5,$6::vector,$7,$8,$9,$10,$11,$12,$13,TRUE,$14,NOW()
                )
                ON CONFLICT (
                    normalized_query_hash,
                    small_talk_type,
                    embedding_model,
                    cache_version,
                    prompt_version
                )
                DO UPDATE SET
                    query_text = EXCLUDED.query_text,
                    normalized_query = EXCLUDED.normalized_query,
                    response_text = EXCLUDED.response_text,
                    embedding = EXCLUDED.embedding,
                    intent = EXCLUDED.intent,
                    category = EXCLUDED.category,
                    subcategory = EXCLUDED.subcategory,
                    active = TRUE,
                    expires_at = EXCLUDED.expires_at,
                    updated_at = NOW()
                RETURNING cache_id
            """,
            uuid.UUID(entry["cache_id"]),
            entry["query_text"],
            entry["normalized_query"],
            entry["normalized_query_hash"],
            entry["response_text"],
            vector_literal(entry["embedding"]),
            entry["small_talk_type"],
            entry["intent"],
            entry["category"],
            entry.get("subcategory") or "",
            entry["embedding_model"],
            entry["cache_version"],
            entry["prompt_version"],
            datetime.fromisoformat(entry["expires_at"]),
            )

    def _event_type_counts(self, events: list[tuple[str, dict[str, Any]]]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for _, event in events:
            event_type = str(event.get("event_type"))
            counts[event_type] = counts.get(event_type, 0) + 1
        return counts


async def main() -> None:
    worker = DbWriteWorker()
    try:
        await worker.start()
    finally:
        await worker.redis.close()


if __name__ == "__main__":
    asyncio.run(main())
