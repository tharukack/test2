import sys
import uuid, json, time
from contextlib import asynccontextmanager, nullcontext
from app.db.pool import get_pool
from typing import List, Dict, Tuple, Optional
from app.types.output_llm_type import ClassificationItem
from pydantic import BaseModel
from typing import Any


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

    async def add_message(
        self,
        session_id: uuid.UUID,
        patient_id: str,
        role: str,
        text: str,
        turn_id: Optional[uuid.UUID] = None,
        synced_with_hb: bool = False,
    ) -> uuid.UUID:
        message_id = uuid.uuid4()
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO conversation_messages(
                    message_id, session_id, turn_id, patient_id, role, text, synced_with_hb
                )
                VALUES ($1,$2,$3,$4,$5,$6,$7)
            """, message_id, session_id, turn_id, patient_id, role, text, synced_with_hb)
        return message_id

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
        perf_trace=None,
    ) -> List[Tuple[uuid.UUID, str]]:
        """
        Updates conversation_turn metadata.
        Returns synthetic list of (norm_id, norm_text) for in-memory correlation.
        """
        async with self._db_conn(perf_trace, "db_save_cleaning_classification") as conn:
            with self._span(perf_trace, "db_save_cleaning_classification_execute"):
                await conn.execute("""
                    UPDATE conversation_turns
                    SET cleaned_queries=$2::jsonb,
                        normalized_queries=$3::jsonb,
                        is_small_talk=$4,
                        calming_response=$5,
                        small_talk_response=$6,
                        classification =$7::jsonb,
                        needs_web_search=$8,
                        updated_at=NOW()
                    WHERE turn_id=$1
                """,
                turn_id,
                cleaned_list,
                normalized_list,
                is_small_talk,
                calming_response,
                small_talk_response,
                self.to_jsonable(classification),
                needs_web_search
                )

        norm_pairs: List[Tuple[uuid.UUID, str]] = [
            (uuid.uuid4(), norm_text)
            for norm_text in normalized_list
        ]
        return norm_pairs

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
        perf_trace=None,
    ):
        async with self._db_conn(perf_trace, "db_finish_turn") as conn:
            with self._span(perf_trace, "db_finish_turn_execute"):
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
                        updated_at=NOW(),
                        completed_at=NOW()
                    WHERE turn_id=$1
                """,
                turn_id,
                llm_response,
                self.to_jsonable(kb_item_ids),
                status,
                semantic_cache_hit,
                semantic_cache_id,
                semantic_cache_score,
                semantic_cache_mode,
                self.to_jsonable([str(cache_id) for cache_id in semantic_cache_ids] if semantic_cache_ids else None),
                semantic_cache_combiner_model,
                small_talk_cache_hit,
                small_talk_cache_id,
                small_talk_cache_score,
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

    async def get_unsynced_messages(self, patient_id: str) -> List[Dict[str, Any]]:
        pool = await get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT message_id, role, text, created_at
                FROM conversation_messages
                WHERE patient_id = $1
                  AND synced_with_hb = FALSE
                ORDER BY created_at ASC, message_id ASC
            """, patient_id)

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
