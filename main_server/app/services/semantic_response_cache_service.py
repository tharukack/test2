from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import sys
import threading
import uuid
from contextlib import asynccontextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

import numpy as np

from app.core.config import Config
from app.db.pool import get_pool
from app.types.output_llm_type import ClassificationItem, OpenAICleanResponse
from app.utils.text_templates import DETERMINISTIC_HELPER_PHRASES

try:
    import faiss
except ModuleNotFoundError:
    faiss = None


logger = logging.getLogger(__name__)
config = Config()
DETERMINISTIC_COMBINER_MODEL = "deterministic-v1"
DETERMINISTIC_SIMILARITY_THRESHOLD = 0.94


@dataclass(frozen=True)
class SemanticCacheCandidate:
    normalized_query: str
    classification: ClassificationItem
    embedding: list[float]


@dataclass(frozen=True)
class SemanticCacheLookupResult:
    cache_id: uuid.UUID
    response_text: str
    combinable_answer: Optional[str]
    score: float
    kb_item_ids: Optional[list[str]]
    candidate: Optional[SemanticCacheCandidate] = None


@dataclass(frozen=True)
class MultiSemanticCacheLookupResult:
    hits: list[SemanticCacheLookupResult]
    min_score: float
    cache_ids: list[uuid.UUID]
    kb_item_ids: list[str]


@dataclass(frozen=True)
class SemanticCacheIndexEntry:
    cache_id: uuid.UUID
    normalized_query: str
    response_text: str
    combinable_answer: Optional[str]
    embedding: list[float]
    intent: str
    category: str
    subcategory: str
    kb_item_ids: Optional[list[str]]
    expires_at: datetime
    active: bool = True


class SemanticResponseCacheService:
    def __init__(self, embed_query: Callable[[str], list[float]]):
        self.embed_query = embed_query
        self._index_lock = threading.RLock()
        self._entries: list[SemanticCacheIndexEntry] = []
        self._faiss_index = None
        self._numpy_index: Optional[np.ndarray] = None
        self._refresh_task: Optional[asyncio.Task] = None

    def _normalise_query(self, text: str) -> str:
        return " ".join((text or "").strip().lower().split())

    def _span(self, perf_trace, name: str, **metadata: Any):
        if perf_trace is not None and getattr(perf_trace, "enabled", False):
            return perf_trace.span(name, **metadata)
        return nullcontext()

    def _set_trace_metadata(self, perf_trace, **metadata: Any) -> None:
        if perf_trace is not None and getattr(perf_trace, "enabled", False):
            perf_trace.set_metadata(**metadata)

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

    async def _embed_query_traced(self, query: str, perf_trace=None) -> list[float]:
        with self._span(perf_trace, "semantic_cache_embed_execute"):
            return self.embed_query(query)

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
            embedding = await self._embed_query_traced(candidate.normalized_query, perf_trace=perf_trace)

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

    def _parse_vector_text(self, value: Any) -> list[float]:
        if value is None:
            return []

        if isinstance(value, list):
            return [float(item) for item in value]

        text = str(value).strip()
        if text.startswith("[") and text.endswith("]"):
            text = text[1:-1]

        if not text:
            return []

        return [float(item) for item in text.split(",")]

    def _normalise_vectors(self, vectors: np.ndarray) -> np.ndarray:
        if vectors.size == 0:
            return vectors

        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return vectors / norms

    def _build_index(self, entries: list[SemanticCacheIndexEntry]):
        if not entries:
            return None, None

        vectors = np.asarray([entry.embedding for entry in entries], dtype="float32")
        vectors = self._normalise_vectors(vectors)

        if faiss is not None:
            index = faiss.IndexFlatIP(vectors.shape[1])
            index.add(vectors)
            return index, None

        return None, vectors

    def _swap_index(self, entries: list[SemanticCacheIndexEntry]) -> None:
        faiss_index, numpy_index = self._build_index(entries)
        with self._index_lock:
            self._entries = entries
            self._faiss_index = faiss_index
            self._numpy_index = numpy_index

    def _is_entry_live(self, entry: SemanticCacheIndexEntry) -> bool:
        expires_at = entry.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)

        return entry.active and expires_at > datetime.now(timezone.utc)

    def _entry_matches_candidate(
        self,
        entry: SemanticCacheIndexEntry,
        candidate: SemanticCacheCandidate,
    ) -> bool:
        item = candidate.classification
        return (
            entry.intent == (item.intent or "")
            and entry.category == (item.category or "")
            and entry.subcategory == (item.subcategory or "")
        )

    async def start(self) -> None:
        if not config.SEMANTIC_CACHE_ENABLED:
            return

        if config.SEMANTIC_CACHE_FAISS_RELOAD_ON_START:
            await self.reload_faiss_index()

        refresh_interval_s = config.SEMANTIC_CACHE_FAISS_REFRESH_INTERVAL_S
        if refresh_interval_s > 0 and self._refresh_task is None:
            self._refresh_task = asyncio.create_task(self._refresh_loop(refresh_interval_s))

    async def stop(self) -> None:
        if self._refresh_task is None:
            return

        self._refresh_task.cancel()
        try:
            await self._refresh_task
        except asyncio.CancelledError:
            pass
        finally:
            self._refresh_task = None

    async def _refresh_loop(self, refresh_interval_s: int) -> None:
        while True:
            await asyncio.sleep(refresh_interval_s)
            try:
                await self.reload_faiss_index()
            except Exception:
                logger.exception("Semantic cache FAISS refresh failed")

    async def reload_faiss_index(self, perf_trace=None) -> None:
        if not config.SEMANTIC_CACHE_ENABLED:
            return

        try:
            with self._span(perf_trace, "semantic_cache_faiss_load"):
                async with self._db_conn(perf_trace, "semantic_cache_faiss_load") as conn:
                    rows = await conn.fetch("""
                        SELECT
                            cache_id,
                            normalized_query,
                            final_response_text,
                            combinable_answer,
                            embedding::text AS embedding_text,
                            intent,
                            category,
                            subcategory,
                            kb_item_ids,
                            expires_at,
                            active
                        FROM semantic_response_cache
                        WHERE active = TRUE
                          AND expires_at > NOW()
                          AND embedding_model = $1
                          AND cache_version = $2
                          AND prompt_version = $3
                          AND kb_version = $4
                        ORDER BY updated_at DESC
                    """,
                    config.EMBEDDING_MODEL,
                    config.SEMANTIC_CACHE_VERSION,
                    config.SEMANTIC_CACHE_PROMPT_VERSION,
                    config.SEMANTIC_CACHE_KB_VERSION,
                    )

            entries: list[SemanticCacheIndexEntry] = []
            for row in rows:
                embedding = self._parse_vector_text(row["embedding_text"])
                if not embedding:
                    continue

                entries.append(SemanticCacheIndexEntry(
                    cache_id=row["cache_id"],
                    normalized_query=row["normalized_query"],
                    response_text=row["final_response_text"],
                    combinable_answer=row["combinable_answer"],
                    embedding=embedding,
                    intent=row["intent"] or "",
                    category=row["category"] or "",
                    subcategory=row["subcategory"] or "",
                    kb_item_ids=self._coerce_kb_item_ids(row["kb_item_ids"]),
                    expires_at=row["expires_at"],
                    active=bool(row["active"]),
                ))

            with self._span(perf_trace, "semantic_cache_faiss_build", entry_count=len(entries)):
                await asyncio.to_thread(self._swap_index, entries)

            logger.info("✅ Loaded semantic response cache FAISS index entries=%s", len(entries))

        except Exception:
            logger.exception("❌ Semantic cache FAISS load failed")

    def _index_size(self) -> int:
        with self._index_lock:
            return len(self._entries)

    async def _search_index(
        self,
        candidate: SemanticCacheCandidate,
        perf_trace=None,
        trace_prefix: str = "semantic_cache_faiss",
    ) -> Optional[SemanticCacheLookupResult]:
        if self._index_size() == 0:
            return None

        candidate = await self._candidate_with_embedding(
            candidate,
            perf_trace=perf_trace,
            span_name=f"{trace_prefix}_embed",
        )

        query_vector = np.asarray([candidate.embedding], dtype="float32")
        query_vector = self._normalise_vectors(query_vector)
        top_k = max(1, config.SEMANTIC_CACHE_FAISS_TOP_K)

        with self._span(perf_trace, f"{trace_prefix}_search"):
            with self._index_lock:
                entries = self._entries
                faiss_index = self._faiss_index
                numpy_index = self._numpy_index

            if not entries:
                return None

            limit = min(top_k, len(entries))
            if faiss_index is not None:
                scores, idxs = faiss_index.search(query_vector, limit)
                score_idx_pairs = list(zip(scores[0], idxs[0]))
            elif numpy_index is not None:
                scores = numpy_index @ query_vector[0]
                idxs = np.argsort(scores)[::-1][:limit]
                score_idx_pairs = [(scores[index], index) for index in idxs]
            else:
                return None

            for score_value, index_value in score_idx_pairs:
                index = int(index_value)
                if index < 0 or index >= len(entries):
                    continue

                entry = entries[index]
                if not self._is_entry_live(entry):
                    continue

                if not self._entry_matches_candidate(entry, candidate):
                    continue

                score = float(score_value or 0.0)
                if score < config.SEMANTIC_CACHE_MIN_SCORE:
                    continue

                return SemanticCacheLookupResult(
                    cache_id=entry.cache_id,
                    response_text=entry.response_text,
                    combinable_answer=entry.combinable_answer,
                    score=score,
                    kb_item_ids=entry.kb_item_ids,
                    candidate=candidate,
                )

        return None

    async def _upsert_index_entry(
        self,
        cache_id: uuid.UUID,
        candidate: SemanticCacheCandidate,
        response_text: str,
        combinable_answer: Optional[str],
        kb_item_ids: Optional[list[str]],
        expires_at: datetime,
        perf_trace=None,
    ) -> None:
        if not candidate.embedding:
            candidate = await self._candidate_with_embedding(
                candidate,
                perf_trace=perf_trace,
                span_name="semantic_cache_save_embed",
            )

        item = candidate.classification
        entry = SemanticCacheIndexEntry(
            cache_id=cache_id,
            normalized_query=candidate.normalized_query,
            response_text=response_text,
            combinable_answer=(combinable_answer or "").strip() or None,
            embedding=candidate.embedding,
            intent=item.intent or "",
            category=item.category or "",
            subcategory=item.subcategory or "",
            kb_item_ids=kb_item_ids,
            expires_at=expires_at,
            active=True,
        )

        with self._span(perf_trace, "semantic_cache_faiss_update"):
            with self._index_lock:
                entries = [
                    existing
                    for existing in self._entries
                    if existing.cache_id != cache_id
                ]
                entries.append(entry)

            await asyncio.to_thread(self._swap_index, entries)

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
        mark_hits: bool = True,
        perf_trace=None,
    ) -> tuple[Optional[SemanticCacheLookupResult], Optional[SemanticCacheCandidate], str]:
        candidate, reason = self.build_candidate_shell(llm_output)
        if candidate is None:
            return None, None, reason

        try:
            if self._index_size() > 0:
                candidate = await self._candidate_with_embedding(
                    candidate,
                    perf_trace=perf_trace,
                    span_name="semantic_cache_single_embed",
                )

            hit = await self._search_index(
                candidate,
                perf_trace=perf_trace,
                trace_prefix="semantic_cache_single",
            )
            if hit is not None:
                if mark_hits:
                    await self.mark_cache_hits([hit.cache_id], perf_trace=perf_trace)
                return hit, hit.candidate or candidate, "hit"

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
        with self._span(perf_trace, "semantic_cache_multi_validate"):
            candidates, reason = self.build_multi_candidate_shells(llm_output)
        if candidates is None:
            self._set_trace_metadata(
                perf_trace,
                semantic_cache_multi_validation_status=reason,
            )
            return None, None, reason

        self._set_trace_metadata(
            perf_trace,
            semantic_cache_multi_validation_status=reason,
            semantic_cache_multi_candidate_count=len(candidates),
        )

        try:
            with self._span(perf_trace, "semantic_cache_multi_index_check"):
                index_size = self._index_size()
            self._set_trace_metadata(
                perf_trace,
                semantic_cache_multi_index_size=index_size,
            )
            if index_size == 0:
                return None, candidates, "partial_or_miss"

            hits: list[SemanticCacheLookupResult] = []
            resolved_candidates: list[SemanticCacheCandidate] = []
            for candidate_index, candidate in enumerate(candidates, start=1):
                try:
                    with self._span(
                        perf_trace,
                        "semantic_cache_multi_candidate_total",
                        candidate_index=candidate_index,
                        query_chars=len(candidate.normalized_query or ""),
                    ):
                        candidate = await self._candidate_with_embedding(
                            candidate,
                            perf_trace=perf_trace,
                            span_name="semantic_cache_multi_embed_one",
                        )
                        hit = await self._search_index(
                            candidate,
                            perf_trace=perf_trace,
                            trace_prefix="semantic_cache_multi",
                        )
                except Exception:
                    logger.exception("Failed to search multi semantic cache")
                    self._set_trace_metadata(
                        perf_trace,
                        semantic_cache_multi_checked_count=len(resolved_candidates),
                        semantic_cache_multi_error_index=candidate_index,
                    )
                    return None, candidates, "lookup_failed"

                if hit is None:
                    self._set_trace_metadata(
                        perf_trace,
                        semantic_cache_multi_checked_count=len(resolved_candidates) + 1,
                        semantic_cache_multi_miss_index=candidate_index,
                    )
                    return None, resolved_candidates or candidates, "partial_or_miss"

                hits.append(hit)
                resolved_candidates.append(hit.candidate or candidate)

            with self._span(perf_trace, "semantic_cache_multi_collect_results", hit_count=len(hits)):
                cache_ids = [hit.cache_id for hit in hits]
                kb_item_ids: set[str] = set()
                for hit in hits:
                    for kb_item_id in hit.kb_item_ids or []:
                        kb_item_ids.add(str(kb_item_id))

            if mark_hits:
                with self._span(perf_trace, "semantic_cache_multi_mark_hits", hit_count=len(cache_ids)):
                    await self.mark_cache_hits(cache_ids, perf_trace=perf_trace)

            self._set_trace_metadata(
                perf_trace,
                semantic_cache_multi_checked_count=len(resolved_candidates),
            )

            return MultiSemanticCacheLookupResult(
                hits=hits,
                min_score=min(hit.score for hit in hits),
                cache_ids=cache_ids,
                kb_item_ids=sorted(kb_item_ids),
            ), resolved_candidates, "hit"

        except Exception:
            logger.exception("Multi semantic cache lookup failed")
            return None, candidates, "lookup_failed"

    def _cosine_similarity(self, left: list[float], right: list[float]) -> float:
        if not left or not right:
            return 0.0

        left_vector = np.asarray(left, dtype="float32")
        right_vector = np.asarray(right, dtype="float32")
        left_norm = float(np.linalg.norm(left_vector))
        right_norm = float(np.linalg.norm(right_vector))
        if left_norm == 0.0 or right_norm == 0.0:
            return 0.0

        return float(np.dot(left_vector, right_vector) / (left_norm * right_norm))

    def _clean_combinable_answer(self, text: str) -> str:
        cleaned = " ".join((text or "").strip().split())
        return cleaned.rstrip()

    def _append_helper_phrase(self, body: str) -> str:
        helper = random.choice(DETERMINISTIC_HELPER_PHRASES)
        body = body.strip()
        if not body:
            return helper

        if body[-1] not in ".!?":
            body = f"{body}."

        return f"{body} {helper}"

    def combine_many_deterministically(
        self,
        result: MultiSemanticCacheLookupResult,
        perf_trace=None,
    ) -> tuple[Optional[str], str, int, int]:
        if result is None or len(result.hits) < 2:
            return None, "not_multi", 0, 0

        with self._span(perf_trace, "semantic_cache_deterministic_combine", hit_count=len(result.hits)):
            if any(not (hit.combinable_answer or "").strip() for hit in result.hits):
                return None, "missing_combinable_answer", 0, 0

            selected: list[SemanticCacheLookupResult] = []
            skipped_similar_count = 0

            with self._span(perf_trace, "semantic_cache_deterministic_dedupe", threshold=DETERMINISTIC_SIMILARITY_THRESHOLD):
                for hit in result.hits:
                    embedding = hit.candidate.embedding if hit.candidate is not None else []
                    is_similar = any(
                        self._cosine_similarity(
                            embedding,
                            selected_hit.candidate.embedding if selected_hit.candidate is not None else [],
                        ) >= DETERMINISTIC_SIMILARITY_THRESHOLD
                        for selected_hit in selected
                    )
                    if is_similar:
                        skipped_similar_count += 1
                        continue

                    selected.append(hit)

            if len(selected) < 2:
                return None, "not_enough_distinct_answers", len(selected), skipped_similar_count

            bodies = [
                self._clean_combinable_answer(hit.combinable_answer or "")
                for hit in selected
            ]
            bodies = [body for body in bodies if body]
            if len(bodies) < 2:
                return None, "not_enough_answer_bodies", len(bodies), skipped_similar_count

            combined = self._append_helper_phrase(" ".join(bodies))
            return combined, "combined", len(bodies), skipped_similar_count

    async def save(
        self,
        candidate: Optional[SemanticCacheCandidate],
        response_text: str,
        combinable_answer: Optional[str] = None,
        kb_item_ids: Optional[list[str]] = None,
        perf_trace=None,
    ) -> Optional[uuid.UUID]:
        if candidate is None or not config.SEMANTIC_CACHE_ENABLED:
            return None

        response_text = (response_text or "").strip()
        if not response_text:
            return None

        try:
            if not candidate.embedding:
                candidate = await self._candidate_with_embedding(
                    candidate,
                    perf_trace=perf_trace,
                    span_name="semantic_cache_save_embed",
                )
        except Exception:
            logger.exception("Failed to embed semantic cache save query")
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
                    cache_id,
                    candidate.normalized_query,
                    query_hash,
                    response_text,
                    (combinable_answer or "").strip() or None,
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
                try:
                    await self._upsert_index_entry(
                        saved_id,
                        candidate,
                        response_text,
                        combinable_answer,
                        kb_item_ids,
                        expires_at,
                        perf_trace=perf_trace,
                    )
                except Exception:
                    logger.exception("Semantic cache FAISS update failed after DB save")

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
