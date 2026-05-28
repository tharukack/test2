from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import threading
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any, Callable, Optional

import numpy as np

from app.core.config import Config
from app.db.pool import get_pool
from app.types.output_llm_type import ClassificationItem, OpenAICleanResponse

try:
    import faiss
except ModuleNotFoundError:
    faiss = None

try:
    from rapidfuzz import fuzz
except ModuleNotFoundError:
    fuzz = None


logger = logging.getLogger(__name__)
config = Config()
SMALL_TALK_CACHE_REFRESH_INTERVAL_S = 300


_WORD_RE = re.compile(r"[a-zA-Z']+")
_FILLER_WORDS = {
    "ah",
    "eh",
    "em",
    "erm",
    "hm",
    "hmm",
    "mm",
    "mmm",
    "uh",
    "uhh",
    "um",
    "umm",
}
_BLOCKED_RE = re.compile(
    r"\b("
    r"dizzy|chest|pain|faint|breath|breathing|palpitation|palpitations|"
    r"numb|unwell|sick|emergency|doctor|clinic|call|help|"
    r"sticker|stickers|patch|patches|order|recording|record|device|bug|"
    r"heartbug|heart|reconnect|bluetooth|shower|travel|profile|account|"
    r"how many days|remaining|enrollment|manual|trace"
    r")\b",
    re.IGNORECASE,
)
_HEARING_CHECK_RE = re.compile(
    r"\b("
    r"can you hear me|can you hear me now|can you still hear me|"
    r"do you hear me|are you able to hear me|you hear me"
    r")\b",
    re.IGNORECASE,
)
_PRESENCE_CHECK_RE = re.compile(
    r"\b("
    r"are you still there|are you there|you still there|"
    r"are you with me|you there"
    r")\b",
    re.IGNORECASE,
)
_LISTENING_CHECK_RE = re.compile(
    r"\b("
    r"are you listening|can you listen|can you understand me|"
    r"do you understand me|did you understand me"
    r")\b",
    re.IGNORECASE,
)
_AGREEMENT_DISAGREEMENT_RE = re.compile(
    r"^(?:"
    r"yes|yeah|yep|yup|yea|sure|ok|okay|alright|all right|"
    r"correct|right|exactly|absolutely|definitely|please do|do it|"
    r"go ahead|sounds good|that works|"
    r"no|nope|nah|not now|not really|no thanks|no thank you|"
    r"don't|dont|cancel|stop|"
    r"no worries|all good|that's all right|thats all right|"
    r"that's alright|thats alright"
    r")$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SmallTalkCacheLookupResult:
    cache_id: Optional[uuid.UUID]
    response_text: str
    score: float
    match_type: str


@dataclass(frozen=True)
class SmallTalkCacheEntry:
    query_text: str
    normalized_query: str
    response_text: str
    small_talk_type: str
    classification: ClassificationItem
    embedding: list[float]
    cache_id: Optional[uuid.UUID] = None
    query_hash: str = ""
    expires_at: Optional[datetime] = None
    persisted: bool = False


@dataclass(frozen=True)
class _SmallTalkTypeIndex:
    entries: list[SmallTalkCacheEntry]
    faiss_index: Any = None
    numpy_index: Optional[np.ndarray] = None


class SmallTalkCacheService:
    def __init__(self, embed_query: Callable[[str], list[float]]):
        self.embed_query = embed_query
        self._index_lock = threading.RLock()
        self._entries: list[SmallTalkCacheEntry] = []
        self._exact_index: dict[tuple[str, str], SmallTalkCacheEntry] = {}
        self._entries_by_type: dict[str, list[SmallTalkCacheEntry]] = {}
        self._semantic_by_type: dict[str, _SmallTalkTypeIndex] = {}
        self._refresh_task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        if not config.SMALL_TALK_CACHE_ENABLED:
            return

        await self.reload_index()

        if self._refresh_task is None:
            self._refresh_task = asyncio.create_task(
                self._refresh_loop(SMALL_TALK_CACHE_REFRESH_INTERVAL_S)
            )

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
                await self.reload_index()
            except Exception:
                logger.exception("Small-talk cache refresh failed")

    def normalize_query(self, text: str) -> str:
        words = _WORD_RE.findall((text or "").lower())
        return " ".join(words)

    def clean_lookup_text(self, text: str) -> str:
        words = [
            word
            for word in self.normalize_query(text).split()
            if word not in _FILLER_WORDS
        ]
        if not words:
            return ""

        deduped_words: list[str] = []
        for word in words:
            if not deduped_words or deduped_words[-1] != word:
                deduped_words.append(word)

        return " ".join(self._collapse_repeated_phrases(deduped_words))

    def _collapse_repeated_phrases(self, words: list[str]) -> list[str]:
        if len(words) < 4:
            return words

        changed = True
        while changed:
            changed = False
            result: list[str] = []
            index = 0

            while index < len(words):
                collapsed = False
                max_phrase_size = min(6, (len(words) - index) // 2)
                for phrase_size in range(max_phrase_size, 1, -1):
                    phrase = words[index:index + phrase_size]
                    repeat_count = 1

                    while (
                        words[
                            index + repeat_count * phrase_size:
                            index + (repeat_count + 1) * phrase_size
                        ] == phrase
                    ):
                        repeat_count += 1

                    if repeat_count > 1:
                        result.extend(phrase)
                        index += repeat_count * phrase_size
                        changed = True
                        collapsed = True
                        break

                if not collapsed:
                    result.append(words[index])
                    index += 1

            words = result

        return words

    def infer_small_talk_type(self, text: str) -> Optional[str]:
        normalized = self.normalize_query(text)
        if not normalized:
            return None

        if re.search(r"\b(thanks|thank|thx|cheers)\b", normalized):
            return "gratitude"
        if re.search(r"\b(bye|goodbye|see you|talk later|catch you)\b", normalized):
            return "farewell"
        if re.search(r"\b(your name|who are you|what are you|are you bugsy)\b", normalized):
            return "identity"
        if _HEARING_CHECK_RE.search(normalized):
            return "greeting"
        if _PRESENCE_CHECK_RE.search(normalized):
            return "casual"
        if _LISTENING_CHECK_RE.search(normalized):
            return "casual"
        if re.search(r"\b(how are you|how's it going|hows it going|how s it going|are you there)\b", normalized):
            return "casual"
        if re.search(r"\b(hi|hello|hey|morning|afternoon|evening)\b", normalized):
            return "greeting"

        return None

    def is_safe_lookup_text(self, text: str) -> tuple[bool, str]:
        if not config.SMALL_TALK_CACHE_ENABLED:
            return False, "disabled"

        raw_normalized = self.normalize_query(text)
        if not raw_normalized:
            return False, "empty"

        if _BLOCKED_RE.search(raw_normalized):
            return False, "blocked_keyword"

        normalized = self.clean_lookup_text(text)
        if not normalized:
            return False, "empty"

        if _AGREEMENT_DISAGREEMENT_RE.fullmatch(normalized):
            return False, "agreement_disagreement"

        word_count = len(normalized.split())
        if word_count > config.SMALL_TALK_CACHE_MAX_WORDS:
            return False, "too_long"

        small_talk_type = self.infer_small_talk_type(normalized)
        if small_talk_type is None:
            return False, "unknown_small_talk_type"

        return True, small_talk_type

    def _is_cacheable_small_talk_classification(self, item: ClassificationItem) -> bool:
        if (
            item.intent == "QUESTION_INTENT"
            and item.category == "SMALL_TALK_Q"
            and item.subcategory == "GENERAL"
        ):
            return True

        if (
            item.intent == "SOCIAL_INTENT"
            and item.category == "SOCIAL_NON_ENDING"
        ):
            return True

        return False

    def is_pure_small_talk(self, llm_output: OpenAICleanResponse) -> tuple[bool, Optional[ClassificationItem]]:
        if llm_output is None or not llm_output.is_small_talk:
            return False, None

        classifications = llm_output.classification or []
        if not classifications:
            return False, None

        if all(self._is_cacheable_small_talk_classification(item) for item in classifications):
            return True, classifications[0]

        return False, None

    def _vector_literal(self, embedding: list[float]) -> str:
        return "[" + ",".join(f"{float(value):.8f}" for value in embedding) + "]"

    def _query_hash(self, normalized_query: str, small_talk_type: str) -> str:
        raw = "|".join([
            config.SMALL_TALK_CACHE_VERSION,
            config.SMALL_TALK_CACHE_PROMPT_VERSION,
            config.EMBEDDING_MODEL,
            small_talk_type,
            normalized_query,
        ])
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _fuzzy_score(self, left: str, right: str) -> float:
        if fuzz is not None:
            return float(fuzz.WRatio(left, right))
        return SequenceMatcher(None, left, right).ratio() * 100.0

    def _coerce_cache_id(self, value: Any) -> Optional[uuid.UUID]:
        if value is None:
            return None
        if isinstance(value, uuid.UUID):
            return value
        return uuid.UUID(str(value))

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

    def _entry_identity(self, entry: SmallTalkCacheEntry) -> tuple[str, str]:
        query_hash = entry.query_hash or self._query_hash(entry.normalized_query, entry.small_talk_type)
        return entry.small_talk_type, query_hash

    def _is_entry_live(self, entry: SmallTalkCacheEntry) -> bool:
        expires_at = entry.expires_at
        if expires_at is None:
            return True
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return expires_at > datetime.now(timezone.utc)

    def _build_type_index(self, entries: list[SmallTalkCacheEntry]) -> _SmallTalkTypeIndex:
        if not entries:
            return _SmallTalkTypeIndex(entries=[])

        vectors = np.asarray([entry.embedding for entry in entries], dtype="float32")
        vectors = self._normalise_vectors(vectors)

        if faiss is not None:
            index = faiss.IndexFlatIP(vectors.shape[1])
            index.add(vectors)
            return _SmallTalkTypeIndex(entries=entries, faiss_index=index)

        return _SmallTalkTypeIndex(entries=entries, numpy_index=vectors)

    def _build_indexes(
        self,
        entries: list[SmallTalkCacheEntry],
    ) -> tuple[
        dict[tuple[str, str], SmallTalkCacheEntry],
        dict[str, list[SmallTalkCacheEntry]],
        dict[str, _SmallTalkTypeIndex],
    ]:
        exact_index: dict[tuple[str, str], SmallTalkCacheEntry] = {}
        entries_by_type: dict[str, list[SmallTalkCacheEntry]] = {}

        for entry in entries:
            if not self._is_entry_live(entry):
                continue

            entries_by_type.setdefault(entry.small_talk_type, []).append(entry)
            exact_index.setdefault((entry.small_talk_type, entry.normalized_query), entry)

        semantic_by_type = {
            small_talk_type: self._build_type_index(type_entries)
            for small_talk_type, type_entries in entries_by_type.items()
        }
        return exact_index, entries_by_type, semantic_by_type

    def _swap_index(self, entries: list[SmallTalkCacheEntry]) -> None:
        live_entries = [entry for entry in entries if self._is_entry_live(entry)]
        exact_index, entries_by_type, semantic_by_type = self._build_indexes(live_entries)
        with self._index_lock:
            self._entries = live_entries
            self._exact_index = exact_index
            self._entries_by_type = entries_by_type
            self._semantic_by_type = semantic_by_type

    def _upsert_entries_sync(self, entries: list[SmallTalkCacheEntry]) -> None:
        with self._index_lock:
            by_identity = {
                self._entry_identity(entry): entry
                for entry in self._entries
                if self._is_entry_live(entry)
            }

            for entry in entries:
                by_identity[self._entry_identity(entry)] = entry

            live_entries = [
                entry
                for entry in by_identity.values()
                if self._is_entry_live(entry)
            ]
            exact_index, entries_by_type, semantic_by_type = self._build_indexes(live_entries)
            self._entries = live_entries
            self._exact_index = exact_index
            self._entries_by_type = entries_by_type
            self._semantic_by_type = semantic_by_type

    def _index_size(self) -> int:
        with self._index_lock:
            return len(self._entries)

    async def reload_index(self) -> None:
        if not config.SMALL_TALK_CACHE_ENABLED:
            return

        try:
            pool = await get_pool()
            async with pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT
                        cache_id,
                        query_text,
                        normalized_query,
                        normalized_query_hash,
                        response_text,
                        embedding::text AS embedding_text,
                        small_talk_type,
                        intent,
                        category,
                        subcategory,
                        expires_at
                    FROM small_talk_response_cache
                    WHERE active = TRUE
                      AND expires_at > NOW()
                      AND embedding_model = $1
                      AND cache_version = $2
                      AND prompt_version = $3
                    ORDER BY hit_count DESC, created_at DESC
                """,
                config.EMBEDDING_MODEL,
                config.SMALL_TALK_CACHE_VERSION,
                config.SMALL_TALK_CACHE_PROMPT_VERSION,
                )

            entries: list[SmallTalkCacheEntry] = []
            for row in rows:
                embedding = self._parse_vector_text(row["embedding_text"])
                if not embedding:
                    continue

                entries.append(SmallTalkCacheEntry(
                    cache_id=self._coerce_cache_id(row["cache_id"]),
                    query_text=row["query_text"],
                    normalized_query=row["normalized_query"],
                    query_hash=row["normalized_query_hash"],
                    response_text=row["response_text"],
                    embedding=embedding,
                    small_talk_type=row["small_talk_type"],
                    classification=ClassificationItem(
                        intent=row["intent"] or "",
                        category=row["category"] or "",
                        subcategory=row["subcategory"] or "",
                        confidence=1.0,
                    ),
                    expires_at=row["expires_at"],
                    persisted=True,
                ))

            await asyncio.to_thread(self._swap_index, entries)
            logger.info("✅ Loaded small-talk cache index entries=%s", len(entries))

        except Exception:
            logger.exception("❌ Small-talk cache index load failed")

    async def upsert_entries(self, entries: list[SmallTalkCacheEntry]) -> None:
        if not entries:
            return

        await asyncio.to_thread(self._upsert_entries_sync, entries)

    def _lookup_exact(
        self,
        normalized_query: str,
        small_talk_type: str,
    ) -> Optional[SmallTalkCacheLookupResult]:
        with self._index_lock:
            entry = self._exact_index.get((small_talk_type, normalized_query))

        if entry is None or not self._is_entry_live(entry):
            return None

        return SmallTalkCacheLookupResult(
            cache_id=entry.cache_id if entry.persisted else None,
            response_text=entry.response_text,
            score=1.0,
            match_type="exact",
        )

    def _lookup_fuzzy(
        self,
        normalized_query: str,
        small_talk_type: str,
    ) -> Optional[SmallTalkCacheLookupResult]:
        with self._index_lock:
            entries = list(self._entries_by_type.get(small_talk_type, []))

        best_entry = None
        best_score = 0.0
        for entry in entries:
            if not self._is_entry_live(entry):
                continue
            score = self._fuzzy_score(normalized_query, entry.normalized_query)
            if score > best_score:
                best_entry = entry
                best_score = score

        if best_entry is None or best_score < config.SMALL_TALK_CACHE_FUZZY_SCORE:
            return None

        return SmallTalkCacheLookupResult(
            cache_id=best_entry.cache_id if best_entry.persisted else None,
            response_text=best_entry.response_text,
            score=best_score / 100.0,
            match_type="fuzzy",
        )

    def _lookup_semantic(
        self,
        normalized_query: str,
        small_talk_type: str,
    ) -> Optional[SmallTalkCacheLookupResult]:
        with self._index_lock:
            type_index = self._semantic_by_type.get(small_talk_type)

        if type_index is None or not type_index.entries:
            return None

        query_vector = np.asarray([self.embed_query(normalized_query)], dtype="float32")
        query_vector = self._normalise_vectors(query_vector)
        top_k = min(max(1, config.SMALL_TALK_CACHE_TOP_K), len(type_index.entries))

        if type_index.faiss_index is not None:
            scores, idxs = type_index.faiss_index.search(query_vector, top_k)
            score_idx_pairs = list(zip(scores[0], idxs[0]))
        elif type_index.numpy_index is not None:
            scores = type_index.numpy_index @ query_vector[0]
            idxs = np.argsort(scores)[::-1][:top_k]
            score_idx_pairs = [(scores[index], index) for index in idxs]
        else:
            return None

        for score_value, index_value in score_idx_pairs:
            index = int(index_value)
            if index < 0 or index >= len(type_index.entries):
                continue

            entry = type_index.entries[index]
            if not self._is_entry_live(entry):
                continue

            score = float(score_value or 0.0)
            if score < config.SMALL_TALK_CACHE_MIN_SCORE:
                continue

            return SmallTalkCacheLookupResult(
                cache_id=entry.cache_id if entry.persisted else None,
                response_text=entry.response_text,
                score=score,
                match_type="semantic",
            )

        return None

    async def lookup(self, text: str) -> tuple[Optional[SmallTalkCacheLookupResult], str]:
        safe, status = self.is_safe_lookup_text(text)
        if not safe:
            return None, status

        small_talk_type = status
        normalized_query = self.clean_lookup_text(text)

        if self._index_size() == 0:
            return None, "index_unavailable"

        exact = self._lookup_exact(normalized_query, small_talk_type)
        if exact is not None:
            return exact, "exact_hit"

        fuzzy_match = self._lookup_fuzzy(normalized_query, small_talk_type)
        if fuzzy_match is not None:
            return fuzzy_match, "fuzzy_hit"

        try:
            semantic_match = self._lookup_semantic(normalized_query, small_talk_type)
        except Exception:
            logger.exception("Small-talk cache semantic lookup failed")
            return None, "lookup_failed"

        if semantic_match is not None:
            return semantic_match, "semantic_hit"

        return None, "miss"

    async def mark_cache_hits(self, cache_ids: list[uuid.UUID]) -> None:
        if not cache_ids:
            return

        try:
            pool = await get_pool()
            async with pool.acquire() as conn:
                await conn.execute("""
                    UPDATE small_talk_response_cache
                    SET hit_count = hit_count + 1,
                        last_hit_at = NOW(),
                        updated_at = NOW()
                    WHERE cache_id = ANY($1::uuid[])
                """, cache_ids)
        except Exception:
            logger.exception("Failed to mark small-talk cache hits")

    async def save_from_openai(
        self,
        raw_text: str,
        llm_output: OpenAICleanResponse,
    ) -> Optional[uuid.UUID]:
        entries = self.build_entries_from_openai(raw_text, llm_output)
        return await self.save_entries_to_db(entries)

    def build_entries_from_openai(
        self,
        raw_text: str,
        llm_output: OpenAICleanResponse,
    ) -> list[SmallTalkCacheEntry]:
        if not config.SMALL_TALK_CACHE_ENABLED:
            return []

        pure_small_talk, classification = self.is_pure_small_talk(llm_output)
        if not pure_small_talk or classification is None:
            return []

        response_text = (llm_output.small_talk_response or "").strip()
        if not response_text or len(response_text.split()) > 35:
            return []

        if _BLOCKED_RE.search(self.normalize_query(raw_text)):
            return []

        return self._build_save_entries(
            raw_text=raw_text,
            llm_output=llm_output,
            fallback_classification=classification,
            response_text=response_text,
        )

    async def save_entries_to_db(
        self,
        entries: list[SmallTalkCacheEntry],
    ) -> Optional[uuid.UUID]:
        if not entries:
            return None

        try:
            pool = await get_pool()
            async with pool.acquire() as conn:
                saved_id = None
                persisted_entries: list[SmallTalkCacheEntry] = []
                for entry in entries:
                    cache_id = entry.cache_id or uuid.uuid4()
                    vector = self._vector_literal(entry.embedding)
                    query_hash = entry.query_hash or self._query_hash(entry.normalized_query, entry.small_talk_type)
                    expires_at = entry.expires_at or (
                        datetime.now(timezone.utc) + timedelta(days=config.SMALL_TALK_CACHE_TTL_DAYS)
                    )

                    row = await conn.fetchrow("""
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
                    cache_id,
                    entry.query_text,
                    entry.normalized_query,
                    query_hash,
                    entry.response_text,
                    vector,
                    entry.small_talk_type,
                    entry.classification.intent,
                    entry.classification.category,
                    entry.classification.subcategory or "",
                    config.EMBEDDING_MODEL,
                    config.SMALL_TALK_CACHE_VERSION,
                    config.SMALL_TALK_CACHE_PROMPT_VERSION,
                    expires_at,
                    )

                    row_cache_id = row["cache_id"] if row is not None else cache_id
                    if saved_id is None:
                        saved_id = row_cache_id
                    persisted_entries.append(replace(
                        entry,
                        cache_id=row_cache_id,
                        query_hash=query_hash,
                        expires_at=expires_at,
                        persisted=True,
                    ))

                await self.upsert_entries(persisted_entries)
                return saved_id

        except Exception:
            logger.exception("Small-talk cache save failed")
            return None

    def _build_save_entries(
        self,
        raw_text: str,
        llm_output: OpenAICleanResponse,
        fallback_classification: ClassificationItem,
        response_text: str,
    ) -> list[SmallTalkCacheEntry]:
        source_pairs: list[tuple[str, ClassificationItem]] = [(raw_text, fallback_classification)]
        classifications = llm_output.classification or []

        for index, normalized_text in enumerate(llm_output.normalized_text or []):
            classification = classifications[index] if index < len(classifications) else fallback_classification
            source_pairs.append((normalized_text, classification))

        entries: list[SmallTalkCacheEntry] = []
        seen: set[tuple[str, str]] = set()
        expires_at = datetime.now(timezone.utc) + timedelta(days=config.SMALL_TALK_CACHE_TTL_DAYS)
        for query_text, classification in source_pairs:
            safe, status = self.is_safe_lookup_text(query_text)
            if not safe:
                continue

            normalized_query = self.clean_lookup_text(query_text)
            key = (normalized_query, status)
            if key in seen:
                continue
            seen.add(key)

            try:
                embedding = self.embed_query(normalized_query)
            except Exception:
                logger.exception("Failed to embed small-talk cache save query")
                return []

            entries.append(SmallTalkCacheEntry(
                query_text=query_text,
                normalized_query=normalized_query,
                query_hash=self._query_hash(normalized_query, status),
                response_text=response_text,
                small_talk_type=status,
                classification=classification,
                embedding=embedding,
                expires_at=expires_at,
                persisted=False,
            ))

        return entries
