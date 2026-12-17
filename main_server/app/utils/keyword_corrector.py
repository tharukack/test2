from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from metaphone import doublemetaphone
from rapidfuzz.distance import Levenshtein


@dataclass(frozen=True)
class Keyword:
    canonical: str
    safe_aliases: List[str]
    aggressive_aliases: List[str]


class KeywordCorrector:
    """
    SAFE tier:
      - bigram phonetic
      - unigram phonetic
      - unigram edit distance (k<=max_k_safe)

    AGGRESSIVE tier (only if safe didn't match for that token):
      - bigram phonetic (already tried if safe bigram missed; we do agg bigram too)
      - unigram phonetic
      - unigram edit distance (k<=max_k_agg)

    Notes:
      - Canonical replacements are case-insensitive; we output canonical as given.
      - Tokenization matches your Kotlin: [a-z0-9\\s'-], lowercased.
    """

    def __init__(self, max_k_safe: int = 1, max_k_agg: int = 2):
        self.max_k_safe = max_k_safe
        self.max_k_agg = max_k_agg

        # phonetic indexes
        # self.code_to_canon_safe: Dict[str, str] = {}
        # self.code_to_canon_agg: Dict[str, str] = {}

        # alias maps
        self.safe_alias_to_canon: Dict[str, str] = {}
        self.agg_alias_to_canon: Dict[str, str] = {}

        # candidate lists for edit-distance search (prebuilt, lowercased)
        self.safe_candidates: List[Tuple[str, str]] = []  # (candidate_lower, canonical)
        self.agg_candidates: List[Tuple[str, str]] = []

        keywords: List[Keyword] =TERMS

        # canonicals as candidates too
        canonicals = []
        for kw in keywords:
            canonicals.append(kw.canonical)

        # def add_codes(phrase: str, canonical: str, safe: bool):
        #     p = phrase.lower()
        #     a, b = doublemetaphone(p)
        #     idx = self.code_to_canon_safe if safe else self.code_to_canon_agg
        #     if a:
        #         idx.setdefault(a, canonical)
        #     if b:
        #         idx.setdefault(b, canonical)

        for kw in keywords:
            canonical = kw.canonical
            canonical_l = canonical.lower()

            # canonical counts as "safe" (same as your Kotlin)
            # add_codes(canonical, canonical, safe=True)

            # edit candidates: canonical itself is a candidate for both tiers (optional)
            canon_candidate = (canonical_l, canonical)
            self.safe_candidates.append(canon_candidate)
            self.agg_candidates.append(canon_candidate)

            for a in kw.safe_aliases:
                al = a.lower()
                self.safe_alias_to_canon[al] = canonical
                # add_codes(a, canonical, safe=True)
                self.safe_candidates.append((al, canonical))

            for a in kw.aggressive_aliases:
                al = a.lower()
                self.agg_alias_to_canon[al] = canonical
                # add_codes(a, canonical, safe=False)
                self.agg_candidates.append((al, canonical))

        # de-dup edit candidates to reduce work
        self.safe_candidates = self._dedup_candidates(self.safe_candidates)
        self.agg_candidates = self._dedup_candidates(self.agg_candidates)

    @staticmethod
    def _dedup_candidates(items: List[Tuple[str, str]]) -> List[Tuple[str, str]]:
        seen = set()
        out = []
        for cand, canon in items:
            key = (cand, canon)
            if key in seen:
                continue
            seen.add(key)
            out.append((cand, canon))
        return out

    @staticmethod
    def tokenize(text: str) -> List[str]:
        # very close to your Kotlin:
        # lowercase, replace non [a-z0-9\\s'-] with space, split on whitespace
        s = text.lower()
        s = re.sub(r"[^a-z0-9\s'\-]", " ", s)
        parts = re.split(r"\s+", s)
        return [p for p in parts if p]

    # @staticmethod
    # def _dm_codes(s: str) -> Tuple[Optional[str], Optional[str]]:
    #     a, b = doublemetaphone(s.lower())
    #     return (a or None, b or None)

    # def _phonetic_lookup(self, phrase: str, safe: bool) -> Optional[str]:
    #     a, b = self._dm_codes(phrase)
    #     idx = self.code_to_canon_safe if safe else self.code_to_canon_agg
    #     if a and a in idx:
    #         return idx[a]
    #     if b and b in idx:
    #         return idx[b]
    #     return None

    def _is_weak_phrase(self, s: str) -> bool:
        parts = s.split()
        return all(p in WEAK_TOKENS for p in parts)

    def _best_by_edit_distance(self, token: str, safe: bool) -> Optional[str]:
        max_k = self.max_k_safe if safe else self.max_k_agg
        candidates = self.safe_candidates if safe else self.agg_candidates

        best_canon = None
        best_dist = max_k + 1

        # rapidfuzz distance with cutoff is fast; we still scan candidates,
        # but cutoff prunes internally.
        for cand, canon in candidates:
            if " " in cand:      # ✅ skip multi-word aliases for unigram matching
                continue
            d = Levenshtein.distance(token, cand, score_cutoff=max_k)
            if d is None:
                continue  # > max_k
            if d < best_dist:
                best_dist = d
                best_canon = canon
                if d == 0:
                    break

        return best_canon
    
    _span_token_re = re.compile(r"[A-Za-z0-9]+")

    @staticmethod
    def _norm_token(s: str) -> str:
        # matches your Kotlin-ish normalization for matching only
        s = s.lower()
        s = re.sub(r"[^a-z0-9'\-]", " ", s)
        s = re.sub(r"\s+", " ", s).strip()
        return s

    def correct(self, hyp: str) -> str:
        """
        Only replaces matched keyword spans in the ORIGINAL string.
        Keeps punctuation/casing/spacing everywhere else.
        """
        if not hyp or not hyp.strip():
            return hyp

        # tokens with original spans
        toks: List[Tuple[str, int, int]] = [
            (m.group(0), m.start(), m.end())
            for m in self._span_token_re.finditer(hyp)
        ]
        if not toks:
            return hyp

        replacements: List[Tuple[int, int, str]] = []  # (start, end, canonical)

        i = 0
        while i < len(toks):
            handled = False

            # ---- BIGRAM SAFE then BIGRAM AGG ----
            if i + 1 < len(toks):
                t1, s1, e1 = toks[i]
                t2, s2, e2 = toks[i + 1]

                bigram = f"{t1} {t2}"
                bigram_n = self._norm_token(bigram)  # -> "hard bug"

                if not self._is_weak_phrase(bigram_n):
                    canon = (
                        self.safe_alias_to_canon.get(bigram_n)
                        or self.agg_alias_to_canon.get(bigram_n)
                    )
                    if canon:
                        replacements.append((s1, e2, canon))
                        i += 2
                        continue

            if handled:
                continue

            # ---- UNIGRAM SAFE phonetic ----
            t, s, e = toks[i]
            t_n = self._norm_token(t)

            # canon = self._phonetic_lookup(t_n, safe=True)
            # if canon is not None:
            #     replacements.append((s, e, canon))
            #     i += 1
            #     continue

            # ---- UNIGRAM exact alias match ----
            canon = self.safe_alias_to_canon.get(t_n)
            if canon is None and t_n not in WEAK_TOKENS:
                canon = self.agg_alias_to_canon.get(t_n)

            if canon is not None:
                replacements.append((s, e, canon))
                i += 1
                continue

            # ---- UNIGRAM SAFE edit distance (k<=max_k_safe) ----
            canon = self._best_by_edit_distance(t_n, safe=True)
            if canon is not None:
                replacements.append((s, e, canon))
                i += 1
                continue

            # ---- UNIGRAM AGG edit distance (k<=max_k_agg), guarded ----
            # Guard against common short words like "had", "it", "is"
            if t_n not in WEAK_TOKENS and len(t_n) >= 4:
                canon = self._best_by_edit_distance(t_n, safe=False)
                if canon is not None:
                    replacements.append((s, e, canon))

            i += 1

        if not replacements:
            return hyp

        # apply replacements from right -> left so indexes stay valid
        out = hyp
        for s, e, canon in sorted(replacements, key=lambda x: x[0], reverse=True):
            out = out[:s] + canon + out[e:]
        return out


# -----------------------
# HeartBug term list
# -----------------------
HEARTBUG_SAFE = [
    "heartbug", "heart bug", "heart-bug", "hart-bug",
    "heart_bug", "hartbug", "hearbug", "hartburg",
    "hart bug", "heartbur", "heartber"
]

HEARTBUG_AGGRESSIVE = [
    "hartberg", "hardbug", "hard bug", "heart bud", "hardburg", "hardwareberg", "hyberg",
    "heartburg", "heartback", "heart burg", "heart back", "hardwareback", "hardwarebu",
    "hard book", "hard work", "hot book", "hot back", "hot bag", "heart bun", "hard bun",
    "hot dog", "harartwork", "heart bag", "hot bug", "hotbug", "hotbag", "hot park",
    "hard back", "hardbugsy", "hadba", "hamburg", "hard hard", "part book", "pot book", "handag",
    "hard bucker", "hunt bug", "art bug", "hubbuck", "hubbard", "hard buck", "hot buck", "hard part",
    "art buck", "hard park", "hartpark", "Harburger", "Hart Park",
    "heart bog", "heard bug",
]

WEAK_TOKENS = {
    "had", "it", "get", "got", "is", "was", "were", "am",
    "uh", "um", "like", "the", "a", "an", "and", "or",
    "i", "you", "we", "they", "he", "she", "this", "that"
}

TERMS = [
    Keyword("HEARTBUG", safe_aliases=HEARTBUG_SAFE, aggressive_aliases=HEARTBUG_AGGRESSIVE),
]