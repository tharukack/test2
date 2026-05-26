from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import sys
import uuid
from contextlib import asynccontextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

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
        self._embed_semaphore = asyncio.Semaphore(max(1, config.SEMANTIC_CACHE_EMBED_MAX_CONCURRENT))

    def _normalise_query(self, text: str) -> str:
        return " ".join((text or "").strip().lower().split())

    def _span(self, perf_trace, name: str, **metadata: Any):
        if perf_trace is not None and getattr(perf_trace, "enabled", False):
            return perf_trace.span(name, **metadata)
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

    async def _embed_query_async(self, query: str) -> list[float]:
        async with self._embed_semaphore:
            return await asyncio.to_thread(self.embed_query, query)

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

    def _candidate_without_embedding(
        self,
        normalized_query: str,
        item: ClassificationItem,
    ) -> SemanticCacheCandidate:
        return SemanticCacheCandidate(
            normalized_query=normalized_query,
            classification=item,
            embedding=[],
        )

    async def _candidate_with_embedding(
        self,
        candidate: SemanticCacheCandidate,
        perf_trace=None,
        span_name: str = "semantic_cache_embed",
    ) -> SemanticCacheCandidate:
        if candidate.embedding:
            return candidate

        with self._span(perf_trace, span_name):
            embedding = await self._embed_query_async(candidate.normalized_query)

        return SemanticCacheCandidate(
            normalized_query=candidate.normalized_query,
            classification=candidate.classification,
            embedding=embedding,
        )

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

    def build_candidate_shell(
        self,
        llm_output: OpenAICleanResponse,
    ) -> tuple[Optional[SemanticCacheCandidate], str]:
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

        return self._candidate_without_embedding(normalized_query, item), "cacheable"

    async def build_candidate_async(
        self,
        llm_output: OpenAICleanResponse,
        perf_trace=None,
    ) -> tuple[Optional[SemanticCacheCandidate], str]:
        candidate, reason = self.build_candidate_shell(llm_output)
        if candidate is None:
            return None, reason

        try:
            candidate = await self._candidate_with_embedding(
                candidate,
                perf_trace=perf_trace,
                span_name="semantic_cache_single_embed",
            )
        except Exception:
            logger.exception("Failed to embed semantic cache query")
            return None, "embed_failed"

        return candidate, "cacheable"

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

    def can_lookup_many(self, llm_output: OpenAICleanResponse) -> tuple[bool, str]:
        if not config.SEMANTIC_CACHE_ENABLED:
            return False, "disabled"

        if not config.MULTI_INTENT_CACHE_COMBINE_ENABLED:
            return False, "multi_combine_disabled"

        if llm_output is None:
            return False, "missing_llm_output"

        if llm_output.needs_web_search:
            return False, "web_search"

        normalized = llm_output.normalized_text or []
        classifications = llm_output.classification or []

        if len(normalized) <= 1 or len(classifications) <= 1:
            return False, "not_multi_intent"

        if len(normalized) != len(classifications):
            return False, "normalized_classification_mismatch"

        if len(normalized) > config.MULTI_INTENT_CACHE_MAX_ITEMS:
            return False, "too_many_intents"

        for normalized_text, item in zip(normalized, classifications):
            if not self._is_cacheable_classification(item):
                return False, f"not_cacheable:{item.intent}:{item.category}:{item.subcategory}"

            if not self._normalise_query(normalized_text):
                return False, "empty_normalized_query"

        return True, "cacheable"

    async def build_multi_candidates_async(
        self,
        llm_output: OpenAICleanResponse,
        perf_trace=None,
    ) -> tuple[Optional[list[SemanticCacheCandidate]], str]:
        candidates, reason = self.build_multi_candidate_shells(llm_output)
        if candidates is None:
            return None, reason

        embedded_candidates: list[SemanticCacheCandidate] = []
        try:
            with self._span(perf_trace, "semantic_cache_multi_embed", candidate_count=len(candidates)):
                for candidate in candidates:
                    embedded_candidates.append(await self._candidate_with_embedding(candidate))
        except Exception:
            logger.exception("Failed to embed multi semantic cache query")
            return None, "embed_failed"

        return embedded_candidates, "cacheable"

    def build_multi_candidate_shells(
        self,
        llm_output: OpenAICleanResponse,
    ) -> tuple[Optional[list[SemanticCacheCandidate]], str]:
        can_lookup, reason = self.can_lookup_many(llm_output)
        if not can_lookup:
            return None, reason

        normalized = llm_output.normalized_text or []
        classifications = llm_output.classification or []

        candidates: list[SemanticCacheCandidate] = []
        for normalized_text, item in zip(normalized, classifications):
            candidates.append(self._candidate_without_embedding(
                self._normalise_query(normalized_text),
                item,
            ))

        return candidates, "cacheable"

    async def _fetch_exact_candidate_hit(
        self,
        conn,
        candidate: SemanticCacheCandidate,
        perf_trace=None,
        trace_prefix: str = "semantic_cache_exact_hit",
    ) -> Optional[SemanticCacheLookupResult]:
        item = candidate.classification
        query_hash = self._query_hash(candidate)

        with self._span(perf_trace, f"{trace_prefix}_execute"):
            row = await conn.fetchrow("""
                SELECT
                    cache_id,
                    final_response_text,
                    kb_item_ids
                FROM semantic_response_cache
                WHERE active = TRUE
                  AND expires_at > NOW()
                  AND normalized_query_hash = $1
                  AND intent = $2
                  AND category = $3
                  AND subcategory = $4
                  AND embedding_model = $5
                  AND cache_version = $6
                  AND prompt_version = $7
                  AND kb_version = $8
                LIMIT 1
            """,
            query_hash,
            item.intent,
            item.category,
            item.subcategory or "",
            config.EMBEDDING_MODEL,
            config.SEMANTIC_CACHE_VERSION,
            config.SEMANTIC_CACHE_PROMPT_VERSION,
            config.SEMANTIC_CACHE_KB_VERSION,
            )

        if row is None:
            return None

        return SemanticCacheLookupResult(
            cache_id=row["cache_id"],
            response_text=row["final_response_text"],
            score=1.0,
            kb_item_ids=self._coerce_kb_item_ids(row["kb_item_ids"]),
            candidate=candidate,
        )

    async def _fetch_candidate_hit(
        self,
        conn,
        candidate: SemanticCacheCandidate,
        perf_trace=None,
        trace_prefix: str = "semantic_cache_fetch_hit",
    ) -> Optional[SemanticCacheLookupResult]:
        item = candidate.classification
        vector = self._vector_literal(candidate.embedding)
        with self._span(perf_trace, f"{trace_prefix}_execute"):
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

    async def _mark_hits(self, conn, cache_ids: list[uuid.UUID], perf_trace=None) -> None:
        if not cache_ids:
            return

        with self._span(perf_trace, "semantic_cache_mark_hits_execute"):
            await conn.execute("""
                UPDATE semantic_response_cache
                SET hit_count = hit_count + 1,
                    last_hit_at = NOW(),
                    updated_at = NOW()
                WHERE cache_id = ANY($1::uuid[])
            """, cache_ids)

    async def mark_cache_hits(self, cache_ids: list[uuid.UUID], perf_trace=None) -> None:
        try:
            async with self._db_conn(perf_trace, "semantic_cache_mark_hits") as conn:
                await self._mark_hits(conn, cache_ids, perf_trace=perf_trace)
        except Exception:
            logger.exception("Failed to mark semantic cache hits")

    async def lookup(
        self,
        llm_output: OpenAICleanResponse,
        perf_trace=None,
    ) -> tuple[Optional[SemanticCacheLookupResult], Optional[SemanticCacheCandidate], str]:
        candidate, reason = self.build_candidate_shell(llm_output)
        if candidate is None:
            return None, None, reason

        try:
            async with self._db_conn(perf_trace, "semantic_cache_single") as conn:
                hit = await self._fetch_exact_candidate_hit(
                    conn,
                    candidate,
                    perf_trace=perf_trace,
                    trace_prefix="semantic_cache_single_exact_hit",
                )
                if hit is not None:
                    await self._mark_hits(conn, [hit.cache_id], perf_trace=perf_trace)
                    return hit, candidate, "hit"

                candidate = await self._candidate_with_embedding(
                    candidate,
                    perf_trace=perf_trace,
                    span_name="semantic_cache_single_embed",
                )
                hit = await self._fetch_candidate_hit(
                    conn,
                    candidate,
                    perf_trace=perf_trace,
                    trace_prefix="semantic_cache_single_fetch_hit",
                )
                if hit is not None:
                    await self._mark_hits(conn, [hit.cache_id], perf_trace=perf_trace)
                    return hit, candidate, "hit"

        except Exception:
            logger.exception("Semantic cache lookup failed")
            return None, candidate, "lookup_failed"

        return None, candidate, "miss"

    async def lookup_many(
        self,
        llm_output: OpenAICleanResponse,
        mark_hits: bool = True,
        perf_trace=None,
    ) -> tuple[Optional[MultiSemanticCacheLookupResult], Optional[list[SemanticCacheCandidate]], str]:
        candidates, reason = self.build_multi_candidate_shells(llm_output)
        if candidates is None:
            return None, None, reason

        try:
            async with self._db_conn(perf_trace, "semantic_cache_multi") as conn:
                hits: list[SemanticCacheLookupResult] = []
                for candidate in candidates:
                    hit = await self._fetch_exact_candidate_hit(
                        conn,
                        candidate,
                        perf_trace=perf_trace,
                        trace_prefix="semantic_cache_multi_exact_hit",
                    )
                    if hit is not None:
                        hits.append(hit)
                        continue

                    try:
                        candidate = await self._candidate_with_embedding(
                            candidate,
                            perf_trace=perf_trace,
                            span_name="semantic_cache_multi_embed_one",
                        )
                    except Exception:
                        logger.exception("Failed to embed multi semantic cache query")
                        return None, candidates, "embed_failed"

                    hit = await self._fetch_candidate_hit(
                        conn,
                        candidate,
                        perf_trace=perf_trace,
                        trace_prefix="semantic_cache_multi_fetch_hit",
                    )
                    if hit is None:
                        return None, candidates, "partial_or_miss"
                    hits.append(hit)

                cache_ids = [hit.cache_id for hit in hits]
                if mark_hits:
                    await self._mark_hits(conn, cache_ids, perf_trace=perf_trace)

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
        perf_trace=None,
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
            async with self._db_conn(perf_trace, "semantic_cache_save") as conn:
                with self._span(perf_trace, "semantic_cache_save_execute"):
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
