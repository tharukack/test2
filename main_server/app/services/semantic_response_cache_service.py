from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from app.core.config import Config
from app.db.pool import get_pool
from app.types.output_llm_type import ClassificationItem, OpenAICleanResponse


logger = logging.getLogger(__name__)
config = Config()


@dataclass(frozen=True)
class SemanticCacheCandidate:
    normalized_query: str
    classification: ClassificationItem
    embedding: list[float]


@dataclass(frozen=True)
class SemanticCacheLookupResult:
    cache_id: uuid.UUID
    response_text: str
    score: float
    kb_item_ids: Optional[list[str]]
    candidate: Optional[SemanticCacheCandidate] = None


@dataclass(frozen=True)
class MultiSemanticCacheLookupResult:
    hits: list[SemanticCacheLookupResult]
    min_score: float
    cache_ids: list[uuid.UUID]
    kb_item_ids: list[str]


class SemanticResponseCacheService:
    def __init__(self, embed_query: Callable[[str], list[float]]):
        self.embed_query = embed_query

    def _normalise_query(self, text: str) -> str:
        return " ".join((text or "").strip().lower().split())

    def _vector_literal(self, embedding: list[float]) -> str:
        return "[" + ",".join(f"{float(value):.8f}" for value in embedding) + "]"

    def _query_hash(self, candidate: SemanticCacheCandidate) -> str:
        item = candidate.classification
        raw = "|".join([
            config.SEMANTIC_CACHE_VERSION,
            config.SEMANTIC_CACHE_PROMPT_VERSION,
            config.SEMANTIC_CACHE_KB_VERSION,
            config.EMBEDDING_MODEL,
            item.intent or "",
            item.category or "",
            item.subcategory or "",
            candidate.normalized_query,
        ])
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _coerce_kb_item_ids(self, value) -> Optional[list[str]]:
        if value is None:
            return None

        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                return [value]

        if isinstance(value, list):
            return [str(item) for item in value]

        return [str(value)]

    def build_candidate(self, llm_output: OpenAICleanResponse) -> tuple[Optional[SemanticCacheCandidate], str]:
        if not config.SEMANTIC_CACHE_ENABLED:
            return None, "disabled"

        if llm_output is None:
            return None, "missing_llm_output"

        if llm_output.needs_web_search:
            return None, "web_search"

        normalized = llm_output.normalized_text or []
        classifications = llm_output.classification or []

        if len(normalized) != 1 or len(classifications) != 1:
            return None, "multi_or_empty_intent"

        item = classifications[0]
        if not self._is_cacheable_classification(item):
            return None, f"not_cacheable:{item.intent}:{item.category}:{item.subcategory}"

        normalized_query = self._normalise_query(normalized[0])
        if not normalized_query:
            return None, "empty_normalized_query"

        try:
            embedding = self.embed_query(normalized_query)
        except Exception:
            logger.exception("Failed to embed semantic cache query")
            return None, "embed_failed"

        return SemanticCacheCandidate(
            normalized_query=normalized_query,
            classification=item,
            embedding=embedding,
        ), "cacheable"

    def _is_cacheable_classification(self, item: ClassificationItem) -> bool:
        return (
            item.intent == "QUESTION_INTENT"
            and item.category == "COMPANY_KB_Q"
        ) or (
            item.intent == "INFORM_INTENT"
            and item.category == "KB_SEARCH_INFORM"
        )

    def build_multi_candidates(
        self,
        llm_output: OpenAICleanResponse,
    ) -> tuple[Optional[list[SemanticCacheCandidate]], str]:
        if not config.SEMANTIC_CACHE_ENABLED:
            return None, "disabled"

        if not config.MULTI_INTENT_CACHE_COMBINE_ENABLED:
            return None, "multi_combine_disabled"

        if llm_output is None:
            return None, "missing_llm_output"

        if llm_output.needs_web_search:
            return None, "web_search"

        normalized = llm_output.normalized_text or []
        classifications = llm_output.classification or []

        if len(normalized) <= 1 or len(classifications) <= 1:
            return None, "not_multi_intent"

        if len(normalized) != len(classifications):
            return None, "normalized_classification_mismatch"

        if len(normalized) > config.MULTI_INTENT_CACHE_MAX_ITEMS:
            return None, "too_many_intents"

        candidates: list[SemanticCacheCandidate] = []
        for normalized_text, item in zip(normalized, classifications):
            if not self._is_cacheable_classification(item):
                return None, f"not_cacheable:{item.intent}:{item.category}:{item.subcategory}"

            normalized_query = self._normalise_query(normalized_text)
            if not normalized_query:
                return None, "empty_normalized_query"

            try:
                embedding = self.embed_query(normalized_query)
            except Exception:
                logger.exception("Failed to embed multi semantic cache query")
                return None, "embed_failed"

            candidates.append(SemanticCacheCandidate(
                normalized_query=normalized_query,
                classification=item,
                embedding=embedding,
            ))

        return candidates, "cacheable"

    async def _fetch_candidate_hit(
        self,
        conn,
        candidate: SemanticCacheCandidate,
    ) -> Optional[SemanticCacheLookupResult]:
        item = candidate.classification
        vector = self._vector_literal(candidate.embedding)
        rows = await conn.fetch("""
            SELECT
                cache_id,
                final_response_text,
                kb_item_ids,
                1 - (embedding <=> $1::vector) AS score
            FROM semantic_response_cache
            WHERE active = TRUE
              AND expires_at > NOW()
              AND intent = $2
              AND category = $3
              AND subcategory = $4
              AND embedding_model = $5
              AND cache_version = $6
              AND prompt_version = $7
              AND kb_version = $8
            ORDER BY embedding <=> $1::vector
            LIMIT $9
        """,
        vector,
        item.intent,
        item.category,
        item.subcategory or "",
        config.EMBEDDING_MODEL,
        config.SEMANTIC_CACHE_VERSION,
        config.SEMANTIC_CACHE_PROMPT_VERSION,
        config.SEMANTIC_CACHE_KB_VERSION,
        max(1, config.SEMANTIC_CACHE_TOP_K),
        )

        for row in rows:
            score = float(row["score"] or 0.0)
            if score < config.SEMANTIC_CACHE_MIN_SCORE:
                continue

            return SemanticCacheLookupResult(
                cache_id=row["cache_id"],
                response_text=row["final_response_text"],
                score=score,
                kb_item_ids=self._coerce_kb_item_ids(row["kb_item_ids"]),
                candidate=candidate,
            )

        return None

    async def _mark_hits(self, conn, cache_ids: list[uuid.UUID]) -> None:
        if not cache_ids:
            return

        await conn.execute("""
            UPDATE semantic_response_cache
            SET hit_count = hit_count + 1,
                last_hit_at = NOW(),
                updated_at = NOW()
            WHERE cache_id = ANY($1::uuid[])
        """, cache_ids)

    async def mark_cache_hits(self, cache_ids: list[uuid.UUID]) -> None:
        try:
            pool = await get_pool()
            async with pool.acquire() as conn:
                await self._mark_hits(conn, cache_ids)
        except Exception:
            logger.exception("Failed to mark semantic cache hits")

    async def lookup(
        self,
        llm_output: OpenAICleanResponse,
    ) -> tuple[Optional[SemanticCacheLookupResult], Optional[SemanticCacheCandidate], str]:
        candidate, reason = self.build_candidate(llm_output)
        if candidate is None:
            return None, None, reason

        try:
            pool = await get_pool()
            async with pool.acquire() as conn:
                hit = await self._fetch_candidate_hit(conn, candidate)
                if hit is not None:
                    await self._mark_hits(conn, [hit.cache_id])
                    return hit, candidate, "hit"

        except Exception:
            logger.exception("Semantic cache lookup failed")
            return None, candidate, "lookup_failed"

        return None, candidate, "miss"

    async def lookup_many(
        self,
        llm_output: OpenAICleanResponse,
        mark_hits: bool = True,
    ) -> tuple[Optional[MultiSemanticCacheLookupResult], Optional[list[SemanticCacheCandidate]], str]:
        candidates, reason = self.build_multi_candidates(llm_output)
        if candidates is None:
            return None, None, reason

        try:
            pool = await get_pool()
            async with pool.acquire() as conn:
                hits: list[SemanticCacheLookupResult] = []
                for candidate in candidates:
                    hit = await self._fetch_candidate_hit(conn, candidate)
                    if hit is None:
                        return None, candidates, "partial_or_miss"
                    hits.append(hit)

                cache_ids = [hit.cache_id for hit in hits]
                if mark_hits:
                    await self._mark_hits(conn, cache_ids)

                kb_item_ids: set[str] = set()
                for hit in hits:
                    for kb_item_id in hit.kb_item_ids or []:
                        kb_item_ids.add(str(kb_item_id))

                return MultiSemanticCacheLookupResult(
                    hits=hits,
                    min_score=min(hit.score for hit in hits),
                    cache_ids=cache_ids,
                    kb_item_ids=sorted(kb_item_ids),
                ), candidates, "hit"

        except Exception:
            logger.exception("Multi semantic cache lookup failed")
            return None, candidates, "lookup_failed"

    async def save(
        self,
        candidate: Optional[SemanticCacheCandidate],
        response_text: str,
        kb_item_ids: Optional[list[str]] = None,
    ) -> Optional[uuid.UUID]:
        if candidate is None or not config.SEMANTIC_CACHE_ENABLED:
            return None

        response_text = (response_text or "").strip()
        if not response_text:
            return None

        item = candidate.classification
        cache_id = uuid.uuid4()
        expires_at = datetime.now(timezone.utc) + timedelta(days=config.SEMANTIC_CACHE_TTL_DAYS)
        vector = self._vector_literal(candidate.embedding)
        query_hash = self._query_hash(candidate)

        try:
            pool = await get_pool()
            async with pool.acquire() as conn:
                row = await conn.fetchrow("""
                    INSERT INTO semantic_response_cache (
                        cache_id,
                        normalized_query,
                        normalized_query_hash,
                        final_response_text,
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
                        $1,$2,$3,$4,$5::vector,$6,$7,$8,$9::jsonb,$10,$11,$12,$13,TRUE,$14,NOW()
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
                        embedding = EXCLUDED.embedding,
                        kb_item_ids = EXCLUDED.kb_item_ids,
                        active = TRUE,
                        expires_at = EXCLUDED.expires_at,
                        updated_at = NOW()
                    RETURNING cache_id
                """,
                cache_id,
                candidate.normalized_query,
                query_hash,
                response_text,
                vector,
                item.intent,
                item.category,
                item.subcategory or "",
                kb_item_ids,
                config.EMBEDDING_MODEL,
                config.SEMANTIC_CACHE_VERSION,
                config.SEMANTIC_CACHE_PROMPT_VERSION,
                config.SEMANTIC_CACHE_KB_VERSION,
                expires_at,
                )

                saved_id = row["cache_id"] if row is not None else cache_id
                logger.info(
                    "Saved semantic response cache entry id=%s intent=%s category=%s subcategory=%s",
                    saved_id,
                    item.intent,
                    item.category,
                    item.subcategory,
                )
                return saved_id

        except Exception:
            logger.exception("Semantic cache save failed")
            return None
