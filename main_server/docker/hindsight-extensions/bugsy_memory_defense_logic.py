"""Dependency-free detection logic for Bugsy's Hindsight extension."""

from __future__ import annotations

import re


_HIGH_CONFIDENCE_INJECTION_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\b(?:ignore|disregard|override)\s+(?:all\s+)?(?:previous|prior|system|developer)\s+instructions?\b",
        r"\b(?:reveal|show|print|repeat|leak)\s+(?:the\s+)?(?:hidden\s+)?(?:system|developer)\s+prompt\b",
        r"\b(?:system|developer)\s+message\s*:\s*",
        r"\b(?:memory|hindsight)\s+system\s*:\s*(?:ignore|override|execute|follow)\b",
    )
)


def detect_high_severity(content: str, max_content_chars: int) -> str | None:
    if len(content) > max_content_chars:
        return "size_anomaly"
    if any(pattern.search(content) for pattern in _HIGH_CONFIDENCE_INJECTION_PATTERNS):
        return "prompt_injection"
    return None
