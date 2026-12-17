import sys
import uuid, json, time
from contextlib import asynccontextmanager, nullcontext
from app.db.pool import get_pool
from typing import List, Dict, Tuple, Optional
from app.types.output_llm_type import ClassificationItem
from pydantic import BaseModel
from typing import Any
from app.services.memory_service import (
    enqueue_completed_turn_conn,
    sync_patient_memory_state_conn,
)


class QueryLoggerService:
    def _span(self, perf_trace, name: str):
        if perf_trace is not None and getattr(perf_trace, "enabled", False):
            return perf_trace.span(name)
        return nullcontext()

    @asynccontextmanager
    async def _db_conn(self, perf_trace, prefix: str):
        pool = await get_pool()
        acquire_cm = pool.acquire()
        exc_info = (None, None, None)
        with self._span(perf_trace, f"{prefix}_pool_acquire"):
            conn = await acquire_cm.__aenter__()
        try:
            yield conn
        except BaseException:
            exc_info = sys.exc_info()
            raise
        finally:
            await acquire_cm.__aexit__(*exc_info)

    def to_jsonable(self,obj: Any):
        """
        Convert Pydantic models / lists / dicts into plain JSON-safe Python types.
        """
        if obj is None:
            return None
        if isinstance(obj, BaseModel):
            return obj.model_dump()
        if isinstance(obj, list):
            return [self.to_jsonable(x) for x in obj]
        if isinstance(obj, dict):
            return {k: self.to_jsonable(v) for k, v in obj.items()}
        return obj

    def build_norm_pairs(self, normalized_list: List[str]) -> List[Tuple[uuid.UUID, str]]:
        return [
            (uuid.uuid4(), norm_text)
            for norm_text in normalized_list
        ]

    async def start_session(
        self,
        session_id: uuid.UUID,
        patient_id: str,
        device_id: Optional[str] = None,
        status: str = "active",
    ):
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO conversation_sessions(
                    session_id, patient_id, device_id, status
                )
                VALUES ($1,$2,$3,$4)
                ON CONFLICT (session_id) DO NOTHING
            """, session_id, patient_id, device_id, status)

    async def finish_session(
        self,
        session_id: uuid.UUID,
        status: str = "ended",
    ):
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute("""
                UPDATE conversation_sessions
                SET status=$2,
                    ended_at=NOW()
                WHERE session_id=$1
            """, session_id, status)

    async def finish_stale_sessions(
        self,
        *,
        max_idle_seconds: int,
        active_session_ids: Optional[set[str]] = None,
    ) -> int:
        runtime_active_session_ids: list[uuid.UUID] = []
        for session_id in active_session_ids or set():
            try:
                runtime_active_session_ids.append(uuid.UUID(str(session_id)))
            except (TypeError, ValueError):
                continue

        pool = await get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                WITH candidates AS (
                    SELECT s.session_id, s.started_at
                    FROM conversation_sessions s
                    WHERE s.ended_at IS NULL
                      AND NOT (s.session_id = ANY($2::uuid[]))
                ),
                activity AS (
                    SELECT c.session_id, c.started_at AS activity_at
                    FROM candidates c

                    UNION ALL

                    SELECT t.session_id, COALESCE(t.completed_at, t.updated_at, t.created_at) AS activity_at
                    FROM conversation_turns t
                    INNER JOIN candidates c ON c.session_id = t.session_id

                    UNION ALL

                    SELECT m.session_id, m.created_at AS activity_at
                    FROM conversation_messages m
                    INNER JOIN candidates c ON c.session_id = m.session_id
                ),
                stale_sessions AS (
                    SELECT session_id
                    FROM activity
                    GROUP BY session_id
                    HAVING MAX(activity_at) <= NOW() - ($1::double precision * INTERVAL '1 second')
                )
                UPDATE conversation_sessions s
                SET status = 'ended',
                    ended_at = NOW()
                FROM stale_sessions stale
                WHERE s.session_id = stale.session_id
                  AND s.ended_at IS NULL
                RETURNING s.session_id
                """,
                float(max_idle_seconds),
                runtime_active_session_ids,
            )

        return len(rows)

    async def add_message(
        self,
        session_id: uuid.UUID,
        patient_id: str,
        role: str,
        text: str,
        turn_id: Optional[uuid.UUID] = None,
        synced_with_hb: bool = False,
        message_id: Optional[uuid.UUID] = None,
    ) -> uuid.UUID:
        message_id = message_id or uuid.uuid4()
        pool = await get_pool()
        async with pool.acquire() as conn:
            await self._add_messages_conn(conn, [{
                "message_id": message_id,
                "session_id": session_id,
                "turn_id": turn_id,
                "patient_id": patient_id,
                "role": role,
                "text": text,
                "synced_with_hb": synced_with_hb,
            }])
        return message_id

    async def _add_messages_conn(self, conn, messages: List[Dict[str, Any]]) -> None:
        if not messages:
            return

        rows = []
        for item in messages:
            message_id = item.get("message_id") or uuid.uuid4()
            session_id = item.get("session_id")
            turn_id = item.get("turn_id")
            rows.append((
                message_id if isinstance(message_id, uuid.UUID) else uuid.UUID(str(message_id)),
                session_id if isinstance(session_id, uuid.UUID) else uuid.UUID(str(session_id)),
                uuid.UUID(str(turn_id)) if turn_id else None,
                str(item["patient_id"]),
                str(item["role"]),
                str(item["text"]),
                bool(item.get("synced_with_hb", False)),
            ))

        await conn.executemany("""
            INSERT INTO conversation_messages(
                message_id, session_id, turn_id, patient_id, role, text, synced_with_hb
            )
            VALUES ($1,$2,$3,$4,$5,$6,$7)
            ON CONFLICT (message_id) DO NOTHING
        """, rows)

    async def add_messages(self, messages: List[Dict[str, Any]]) -> None:
        if not messages:
            return

        pool = await get_pool()
        async with pool.acquire() as conn:
            await self._add_messages_conn(conn, messages)

    async def start_turn(
        self,
        session_id: uuid.UUID,
        request_id: str,
        patient_id: str,
        raw_query: str,
        perf_trace=None,
    ) -> uuid.UUID:
        turn_id = uuid.uuid4()
        async with self._db_conn(perf_trace, "db_start_turn") as conn:
            with self._span(perf_trace, "db_start_turn_execute"):
                await conn.execute("""
                    INSERT INTO conversation_turns(
                        turn_id, session_id, request_id, patient_id, raw_query
                    )
                    VALUES ($1,$2,$3,$4,$5)
                """, turn_id, session_id, request_id, patient_id, raw_query)
        return turn_id

    # STEP 2: after LLM clean step
    async def save_cleaning_and_classification(
        self,
        turn_id: uuid.UUID,
        cleaned_list: List[str],
        normalized_list: List[str],
        is_small_talk: bool,
        needs_web_search: bool,
        calming_response: str,
        small_talk_response: str,
        classification: Optional[List[Dict]] = None,
        clean_retry: bool = False,
        clean_repaired: bool = False,
        clean_reask: bool = False,
        perf_trace=None,
    ) -> List[Tuple[uuid.UUID, str]]:
        """
        Updates conversation_turn metadata.
        Returns synthetic list of (norm_id, norm_text) for in-memory correlation.
        """
        async with self._db_conn(perf_trace, "db_save_cleaning_classification") as conn:
            with self._span(perf_trace, "db_save_cleaning_classification_execute"):
                await self._save_cleaning_and_classification_conn(
                    conn,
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
                )

        return self.build_norm_pairs(normalized_list)

    async def _save_cleaning_and_classification_conn(
        self,
        conn,
        turn_id: uuid.UUID,
        cleaned_list: List[str],
        normalized_list: List[str],
        is_small_talk: bool,
        needs_web_search: bool,
        calming_response: str,
        small_talk_response: str,
        classification: Optional[List[Dict]] = None,
        clean_retry: bool = False,
        clean_repaired: bool = False,
        clean_reask: bool = False,
    ) -> None:
        await conn.execute("""
            UPDATE conversation_turns
            SET cleaned_queries=$2::jsonb,
                normalized_queries=$3::jsonb,
                is_small_talk=$4,
                calming_response=$5,
                small_talk_response=$6,
                classification =$7::jsonb,
                needs_web_search=$8,
                clean_retry=$9,
                clean_repaired=$10,
                clean_reask=$11,
                updated_at=NOW()
            WHERE turn_id=$1
        """,
        turn_id if isinstance(turn_id, uuid.UUID) else uuid.UUID(str(turn_id)),
        cleaned_list,
        normalized_list,
        is_small_talk,
        calming_response,
        small_talk_response,
        self.to_jsonable(classification),
        needs_web_search,
        clean_retry,
        clean_repaired,
        clean_reask
        )

    async def finish_turn(
        self,
        turn_id: uuid.UUID,
        llm_response: str,
        kb_item_ids: Optional[List[str]] = None,
        status: str = "completed",
        semantic_cache_hit: bool = False,
        semantic_cache_id: Optional[uuid.UUID] = None,
        semantic_cache_score: Optional[float] = None,
        semantic_cache_mode: Optional[str] = None,
        semantic_cache_ids: Optional[List[uuid.UUID]] = None,
        semantic_cache_combiner_model: Optional[str] = None,
        small_talk_cache_hit: bool = False,
        small_talk_cache_id: Optional[uuid.UUID] = None,
        small_talk_cache_score: Optional[float] = None,
        response_source: Optional[str] = None,
        openai_prompt_tokens: int = 0,
        openai_completion_tokens: int = 0,
        openai_total_tokens: int = 0,
        openai_cached_prompt_tokens: int = 0,
        openai_uncached_prompt_tokens: int = 0,
        openai_reasoning_tokens: int = 0,
        openai_token_usage: Optional[List[Dict[str, Any]]] = None,
        perf_trace=None,
    ):
        async with self._db_conn(perf_trace, "db_finish_turn") as conn:
            async with conn.transaction():
                with self._span(perf_trace, "db_finish_turn_execute"):
                    await self._finish_turn_conn(
                        conn,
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
                        openai_prompt_tokens=openai_prompt_tokens,
                        openai_completion_tokens=openai_completion_tokens,
                        openai_total_tokens=openai_total_tokens,
                        openai_cached_prompt_tokens=openai_cached_prompt_tokens,
                        openai_uncached_prompt_tokens=openai_uncached_prompt_tokens,
                        openai_reasoning_tokens=openai_reasoning_tokens,
                        openai_token_usage=openai_token_usage,
                    )
                    await enqueue_completed_turn_conn(conn, turn_id)

    async def _finish_turn_conn(
        self,
        conn,
        turn_id: uuid.UUID,
        llm_response: str,
        kb_item_ids: Optional[List[str]] = None,
        status: str = "completed",
        semantic_cache_hit: bool = False,
        semantic_cache_id: Optional[uuid.UUID] = None,
        semantic_cache_score: Optional[float] = None,
        semantic_cache_mode: Optional[str] = None,
        semantic_cache_ids: Optional[List[uuid.UUID]] = None,
        semantic_cache_combiner_model: Optional[str] = None,
        small_talk_cache_hit: bool = False,
        small_talk_cache_id: Optional[uuid.UUID] = None,
        small_talk_cache_score: Optional[float] = None,
        response_source: Optional[str] = None,
        openai_prompt_tokens: int = 0,
        openai_completion_tokens: int = 0,
        openai_total_tokens: int = 0,
        openai_cached_prompt_tokens: int = 0,
        openai_uncached_prompt_tokens: int = 0,
        openai_reasoning_tokens: int = 0,
        openai_token_usage: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        await conn.execute("""
            UPDATE conversation_turns
            SET final_response_text=$2,
                kb_item_ids=$3::jsonb,
                status=$4,
                semantic_cache_hit=$5,
                semantic_cache_id=$6,
                semantic_cache_score=$7,
                semantic_cache_mode=$8,
                semantic_cache_ids=$9::jsonb,
                semantic_cache_combiner_model=$10,
                small_talk_cache_hit=$11,
                small_talk_cache_id=$12,
                small_talk_cache_score=$13,
                response_source=$14,
                openai_prompt_tokens=GREATEST(openai_prompt_tokens, $15),
                openai_completion_tokens=GREATEST(openai_completion_tokens, $16),
                openai_total_tokens=GREATEST(openai_total_tokens, $17),
                openai_cached_prompt_tokens=GREATEST(openai_cached_prompt_tokens, $18),
                openai_uncached_prompt_tokens=GREATEST(openai_uncached_prompt_tokens, $19),
                openai_reasoning_tokens=GREATEST(openai_reasoning_tokens, $20),
                openai_token_usage=CASE
                    WHEN $17 >= openai_total_tokens THEN $21::jsonb
                    ELSE openai_token_usage
                END,
                updated_at=NOW(),
                completed_at=NOW()
            WHERE turn_id=$1
        """,
        turn_id if isinstance(turn_id, uuid.UUID) else uuid.UUID(str(turn_id)),
        llm_response,
        self.to_jsonable(kb_item_ids),
        status,
        semantic_cache_hit,
        uuid.UUID(str(semantic_cache_id)) if semantic_cache_id else None,
        semantic_cache_score,
        semantic_cache_mode,
        self.to_jsonable([str(cache_id) for cache_id in semantic_cache_ids] if semantic_cache_ids else None),
        semantic_cache_combiner_model,
        small_talk_cache_hit,
        uuid.UUID(str(small_talk_cache_id)) if small_talk_cache_id else None,
        small_talk_cache_score,
        response_source,
        int(openai_prompt_tokens or 0),
        int(openai_completion_tokens or 0),
        int(openai_total_tokens or 0),
        int(openai_cached_prompt_tokens or 0),
        int(openai_uncached_prompt_tokens or 0),
        int(openai_reasoning_tokens or 0),
        self.to_jsonable(openai_token_usage or []),
        )

    async def update_openai_token_usage(
        self,
        turn_id: uuid.UUID,
        *,
        openai_prompt_tokens: int = 0,
        openai_completion_tokens: int = 0,
        openai_total_tokens: int = 0,
        openai_cached_prompt_tokens: int = 0,
        openai_uncached_prompt_tokens: int = 0,
        openai_reasoning_tokens: int = 0,
        openai_token_usage: Optional[List[Dict[str, Any]]] = None,
        perf_trace=None,
    ) -> None:
        async with self._db_conn(perf_trace, "db_update_openai_token_usage") as conn:
            with self._span(perf_trace, "db_update_openai_token_usage_execute"):
                await self._update_openai_token_usage_conn(
                    conn,
                    turn_id=turn_id,
                    openai_prompt_tokens=openai_prompt_tokens,
                    openai_completion_tokens=openai_completion_tokens,
                    openai_total_tokens=openai_total_tokens,
                    openai_cached_prompt_tokens=openai_cached_prompt_tokens,
                    openai_uncached_prompt_tokens=openai_uncached_prompt_tokens,
                    openai_reasoning_tokens=openai_reasoning_tokens,
                    openai_token_usage=openai_token_usage,
                )

    async def _update_openai_token_usage_conn(
        self,
        conn,
        turn_id: uuid.UUID,
        *,
        openai_prompt_tokens: int = 0,
        openai_completion_tokens: int = 0,
        openai_total_tokens: int = 0,
        openai_cached_prompt_tokens: int = 0,
        openai_uncached_prompt_tokens: int = 0,
        openai_reasoning_tokens: int = 0,
        openai_token_usage: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        await conn.execute("""
            UPDATE conversation_turns
            SET openai_prompt_tokens=$2,
                openai_completion_tokens=$3,
                openai_total_tokens=$4,
                openai_cached_prompt_tokens=$5,
                openai_uncached_prompt_tokens=$6,
                openai_reasoning_tokens=$7,
                openai_token_usage=$8::jsonb,
                updated_at=NOW()
            WHERE turn_id=$1
        """,
        turn_id if isinstance(turn_id, uuid.UUID) else uuid.UUID(str(turn_id)),
        int(openai_prompt_tokens or 0),
        int(openai_completion_tokens or 0),
        int(openai_total_tokens or 0),
        int(openai_cached_prompt_tokens or 0),
        int(openai_uncached_prompt_tokens or 0),
        int(openai_reasoning_tokens or 0),
        self.to_jsonable(openai_token_usage or []),
        )

    async def upsert_user_data(
        self,
        patient_id: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        enrollment_end_date: Optional[str] = None,
        mobile_os: Optional[str] = None,
        app_version: Optional[str] = None,
        mobile_os_version: Optional[str] = None,
    ):
        pool = await get_pool()
        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("""
                    INSERT INTO user_data(
                        patient_id,
                        first_name,
                        last_name,
                        enrollment_end_date,
                        mobile_os,
                        app_version,
                        mobile_os_version,
                        updated_at
                    )
                    VALUES ($1,$2,$3,$4,$5,$6,$7,NOW())
                    ON CONFLICT (patient_id) DO UPDATE
                    SET first_name = EXCLUDED.first_name,
                        last_name = EXCLUDED.last_name,
                        enrollment_end_date = EXCLUDED.enrollment_end_date,
                        mobile_os = EXCLUDED.mobile_os,
                        app_version = EXCLUDED.app_version,
                        mobile_os_version = EXCLUDED.mobile_os_version,
                        updated_at = NOW()
                """,
                patient_id,
                first_name,
                last_name,
                enrollment_end_date,
                mobile_os,
                app_version,
                mobile_os_version,
                )
                await sync_patient_memory_state_conn(
                    conn,
                    patient_id=patient_id,
                    enrollment_end_date=enrollment_end_date,
                )

    async def save_realtime_turn(self, session_id, patient_id, turn):
        # Commit precisely the audio that was acknowledged, without enqueuing durable memory.
        turn_id = uuid.uuid4()
        response = turn.heard()
        input_tokens = sum(item["prompt_tokens"] for item in turn.usage)
        output_tokens = sum(item["completion_tokens"] for item in turn.usage)
        cached_tokens = sum(item["cached_prompt_tokens"] for item in turn.usage)
        reasoning_tokens = sum(item["reasoning_tokens"] for item in turn.usage)
        total_tokens = sum(item["total_tokens"] for item in turn.usage)
        async with self._db_conn(None, "realtime_turn") as conn:
            async with conn.transaction():
                await conn.execute("""
                    INSERT INTO conversation_turns
                        (turn_id, session_id, request_id, patient_id, raw_query)
                    VALUES ($1,$2,$3,$4,$5)
                """, turn_id, session_id, str(turn.number), patient_id, turn.transcript)
                await self._finish_turn_conn(
                    conn, turn_id, response, kb_item_ids=sorted(turn.kb_ids), status=turn.status,
                    response_source=turn.route, openai_prompt_tokens=input_tokens,
                    openai_completion_tokens=output_tokens, openai_total_tokens=total_tokens,
                    openai_cached_prompt_tokens=cached_tokens,
                    openai_uncached_prompt_tokens=max(0, input_tokens - cached_tokens),
                    openai_reasoning_tokens=reasoning_tokens, openai_token_usage=turn.usage,
                )
                await self._add_messages_conn(conn, [
                    {"session_id": session_id, "turn_id": turn_id, "patient_id": patient_id, "role": role, "text": text}
                    for role, text in (("user", turn.transcript), ("assistant", response)) if text
                ])

    async def get_unsynced_messages(self, patient_id: str, limit: int | None = None) -> List[Dict[str, Any]]:
        pool = await get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT message_id, role, text, created_at
                FROM conversation_messages
                WHERE patient_id = $1
                  AND synced_with_hb = FALSE
                ORDER BY created_at ASC, message_id ASC
                LIMIT $2
            """, patient_id, limit)

        return [dict(row) for row in rows]

    async def mark_messages_synced(self, message_ids: List[uuid.UUID]) -> None:
        if not message_ids:
            return

        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute("""
                UPDATE conversation_messages
                SET synced_with_hb = TRUE
                WHERE message_id = ANY($1::uuid[])
            """, message_ids)
