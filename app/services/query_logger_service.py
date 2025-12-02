import uuid, json, time
from app.db.pool import get_pool
from typing import List, Dict, Tuple, Optional
from app.types.output_llm_type import ClassificationItem
from pydantic import BaseModel
from typing import Any


class QueryLoggerService:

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

    # STEP 1: insert raw query
    async def start_turn(
        self,
        request_id: str,
        patient_id: str,
        device_id: Optional[str],
        session_id: Optional[str],
        raw_query: str,
    ) -> uuid.UUID:
        turn_id = uuid.uuid4()
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO conversation_turns(
                    turn_id, request_id, patient_id, device_id, session_id, raw_query
                )
                VALUES ($1,$2,$3,$4,$5,$6)
            """, turn_id, request_id, patient_id, device_id, session_id, raw_query)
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
        classification: Optional[List[Dict]] = None
    ) -> List[Tuple[uuid.UUID, str]]:
        """
        Updates conversation_turns and inserts normalized_queries rows.
        Returns list of (norm_id, norm_text)
        """
        pool = await get_pool()

        async with pool.acquire() as conn:
            # update main turn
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

            norm_pairs: List[Tuple[uuid.UUID, str]] = []
            for norm_text in normalized_list:
                norm_id = uuid.uuid4()
                norm_pairs.append((norm_id, norm_text))
                await conn.execute("""
                    INSERT INTO normalized_queries(norm_id, turn_id, norm_text)
                    VALUES ($1,$2,$3)
                """, norm_id, turn_id, norm_text)

        return norm_pairs

    # STEP 3: after each hybrid KB search
    async def save_kb_search_run(
        self,
        turn_id: uuid.UUID,
        norm_id: uuid.UUID,
        query_text: str,
        results_ids: List[str],
        results_questions: List[str],
        results_scores: List[str],
    ) -> uuid.UUID:
        """
        results should already be top-3 (or whatever you want),
        and each item like:
        {"id","question","score","short_answer","tags"}
        """
        search_id = uuid.uuid4()
        pool = await get_pool()

        async with pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO kb_search_runs(search_id, turn_id, norm_id, query_text, results_ids, results_questions, results_scores)
                VALUES ($1,$2,$3,$4,$5,$6::jsonb,$7::jsonb)
            """, search_id, turn_id, norm_id, query_text,results_ids, results_questions, results_scores)

        return search_id

    # STEP 4: end of turn
    async def finish_turn(
        self,
        turn_id: uuid.UUID,
        llm_response: str,
    ):
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute("""
                UPDATE conversation_turns
                SET llm_response=$2,
                    updated_at=NOW()
                WHERE turn_id=$1
            """, turn_id, llm_response)