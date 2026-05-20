from __future__ import annotations

import hashlib
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Callable, Optional

from app.core.config import Config
from app.db.pool import get_pool
from app.types.output_llm_type import ClassificationItem, OpenAICleanResponse

try:
    from rapidfuzz import fuzz
except ModuleNotFoundError:
    fuzz = None


logger = logging.getLogger(__name__)
config = Config()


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


@dataclass(frozen=True)
class SmallTalkCacheLookupResult:
    cache_id: uuid.UUID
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


class SmallTalkCacheService:
    def __init__(self, embed_query: Callable[[str], list[float]]):
        self.embed_query = embed_query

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
        if re.search(r"\b(that's all right|thats all right|that's alright|thats alright|no worries|all good)\b", normalized):
            return "acknowledgement"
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

    async def lookup(self, text: str) -> tuple[Optional[SmallTalkCacheLookupResult], str]:
        safe, status = self.is_safe_lookup_text(text)
        if not safe:
            return None, status

        small_talk_type = status
        normalized_query = self.clean_lookup_text(text)

        try:
            pool = await get_pool()
            async with pool.acquire() as conn:
                exact_row = await conn.fetchrow("""
                    SELECT cache_id, response_text
                    FROM small_talk_response_cache
                    WHERE active = TRUE
                      AND expires_at > NOW()
                      AND normalized_query = $1
                      AND small_talk_type = $2
                      AND embedding_model = $3
                      AND cache_version = $4
                      AND prompt_version = $5
                    ORDER BY hit_count DESC, created_at DESC
                    LIMIT 1
                """,
                normalized_query,
                small_talk_type,
                config.EMBEDDING_MODEL,
                config.SMALL_TALK_CACHE_VERSION,
                config.SMALL_TALK_CACHE_PROMPT_VERSION,
                )

                if exact_row is not None:
                    await self._mark_hit(conn, exact_row["cache_id"])
                    return SmallTalkCacheLookupResult(
                        cache_id=exact_row["cache_id"],
                        response_text=exact_row["response_text"],
                        score=1.0,
                        match_type="exact",
                    ), "exact_hit"

                fuzzy_rows = await conn.fetch("""
                    SELECT cache_id, normalized_query, response_text
                    FROM small_talk_response_cache
                    WHERE active = TRUE
                      AND expires_at > NOW()
                      AND small_talk_type = $1
                      AND embedding_model = $2
                      AND cache_version = $3
                      AND prompt_version = $4
                    ORDER BY hit_count DESC, created_at DESC
                    LIMIT 500
                """,
                small_talk_type,
                config.EMBEDDING_MODEL,
                config.SMALL_TALK_CACHE_VERSION,
                config.SMALL_TALK_CACHE_PROMPT_VERSION,
                )

                best_row = None
                best_score = 0.0
                for row in fuzzy_rows:
                    score = self._fuzzy_score(normalized_query, row["normalized_query"])
                    if score > best_score:
                        best_row = row
                        best_score = score

                if best_row is not None and best_score >= config.SMALL_TALK_CACHE_FUZZY_SCORE:
                    await self._mark_hit(conn, best_row["cache_id"])
                    return SmallTalkCacheLookupResult(
                        cache_id=best_row["cache_id"],
                        response_text=best_row["response_text"],
                        score=best_score / 100.0,
                        match_type="fuzzy",
                    ), "fuzzy_hit"

                try:
                    embedding = self.embed_query(normalized_query)
                except Exception:
                    logger.exception("Failed to embed small-talk cache query")
                    return None, "embed_failed"

                vector = self._vector_literal(embedding)
                semantic_rows = await conn.fetch("""
                    SELECT
                        cache_id,
                        response_text,
                        1 - (embedding <=> $1::vector) AS score
                    FROM small_talk_response_cache
                    WHERE active = TRUE
                      AND expires_at > NOW()
                      AND small_talk_type = $2
                      AND embedding_model = $3
                      AND cache_version = $4
                      AND prompt_version = $5
                    ORDER BY embedding <=> $1::vector
                    LIMIT $6
                """,
                vector,
                small_talk_type,
                config.EMBEDDING_MODEL,
                config.SMALL_TALK_CACHE_VERSION,
                config.SMALL_TALK_CACHE_PROMPT_VERSION,
                max(1, config.SMALL_TALK_CACHE_TOP_K),
                )

                for row in semantic_rows:
                    score = float(row["score"] or 0.0)
                    if score < config.SMALL_TALK_CACHE_MIN_SCORE:
                        continue

                    await self._mark_hit(conn, row["cache_id"])
                    return SmallTalkCacheLookupResult(
                        cache_id=row["cache_id"],
                        response_text=row["response_text"],
                        score=score,
                        match_type="semantic",
                    ), "semantic_hit"

        except Exception:
            logger.exception("Small-talk cache lookup failed")
            return None, "lookup_failed"

        return None, "miss"

    async def _mark_hit(self, conn, cache_id: uuid.UUID) -> None:
        await conn.execute("""
            UPDATE small_talk_response_cache
            SET hit_count = hit_count + 1,
                last_hit_at = NOW(),
                updated_at = NOW()
            WHERE cache_id = $1
        """, cache_id)

    async def save_from_openai(
        self,
        raw_text: str,
        llm_output: OpenAICleanResponse,
    ) -> Optional[uuid.UUID]:
        if not config.SMALL_TALK_CACHE_ENABLED:
            return None

        pure_small_talk, classification = self.is_pure_small_talk(llm_output)
        if not pure_small_talk or classification is None:
            return None

        response_text = (llm_output.small_talk_response or "").strip()
        if not response_text or len(response_text.split()) > 35:
            return None

        if _BLOCKED_RE.search(self.normalize_query(raw_text)):
            return None

        entries = self._build_save_entries(
            raw_text=raw_text,
            llm_output=llm_output,
            fallback_classification=classification,
            response_text=response_text,
        )
        if not entries:
            return None

        expires_at = datetime.now(timezone.utc) + timedelta(days=config.SMALL_TALK_CACHE_TTL_DAYS)

        try:
            pool = await get_pool()
            async with pool.acquire() as conn:
                saved_id = None
                for entry in entries:
                    cache_id = uuid.uuid4()
                    vector = self._vector_literal(entry.embedding)
                    query_hash = self._query_hash(entry.normalized_query, entry.small_talk_type)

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

                    if saved_id is None:
                        saved_id = row["cache_id"] if row is not None else cache_id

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
                response_text=response_text,
                small_talk_type=status,
                classification=classification,
                embedding=embedding,
            ))

        return entries
