import re
import logging
from datetime import datetime
from typing import List, Optional
from zoneinfo import ZoneInfo
import json

logger = logging.getLogger(__name__)


def _map_sync_role(role: str) -> str:
    if role == "user":
        return "PATIENT"
    if role == "assistant":
        return "BUGSY"
    return (role or "").upper()


def _to_iso8601_z(value: datetime) -> str:
    return value.astimezone(ZoneInfo("UTC")).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _format_reminder_period(remind_period: Optional[str]) -> Optional[str]:
    if remind_period is None:
        return None

    try:
        minutes = int(float(remind_period.strip()))
    except (AttributeError, ValueError):
        return None

    if minutes <= 0:
        return None

    hours, remaining_minutes = divmod(minutes, 60)
    parts: list[str] = []

    if hours:
        parts.append(f"{hours} hour" if hours == 1 else f"{hours} hours")
    if remaining_minutes:
        parts.append(
            f"{remaining_minutes} minute"
            if remaining_minutes == 1
            else f"{remaining_minutes} minutes"
        )

    return " and ".join(parts)


def clean_and_split_text(text: str) -> List[str]:
    """
    Cleans and splits input transcription text into a list of short, clear sentences.

    Steps:
    - Remove leading/trailing quotes
    - Remove any text inside (), [], or {}
    - Split by punctuation marks (.?!;)
    - Strip whitespace and leading/trailing punctuation
    - Return non-empty cleaned segments
    """
    if not text:
        return []

    # 1. Remove leading/trailing quotes
    text = text.strip().strip('"“”\'‘’')

    # 2. Remove text inside parentheses or brackets
    text = re.sub(r'\s*[\(\[\{].*?[\)\]\}]\s*', ' ', text)

    # 3. Split by punctuation marks that often end or separate sentences
    parts = re.split(r'[.?!;]+', text)

    cleaned_sentences = []
    for part in parts:
        # 4. Trim whitespace and remove stray punctuation
        cleaned = part.strip()
        cleaned = re.sub(r'^[^A-Za-z0-9]+|[^A-Za-z0-9]+$', '', cleaned)
        if cleaned:
            cleaned_sentences.append(cleaned)

    return cleaned_sentences



def parse_llm_json(raw: str):
    """
    Tries to parse the LLM response into a dict with 'clean_text' and 'normalized_text'.
    Handles nested JSON, stringified JSON, and trailing commas.
    """
    raw = raw.strip()

    # Remove Markdown formatting if present
    raw = re.sub(r"^```(json|JSON)?", "", raw)
    raw = re.sub(r"```$", "", raw)

    # ✅ Remove trailing commas inside lists/objects
    raw = re.sub(r",\s*([\]\}])", r"\1", raw)

    # Case 1: Try to parse directly
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            inner_candidate = parsed.get("clean_text")
            # Handle nested JSON text in clean_text
            if (
                isinstance(inner_candidate, list)
                and len(inner_candidate) == 1
                and isinstance(inner_candidate[0], str)
                and inner_candidate[0].strip().startswith("{")
            ):
                try:
                    inner_json = json.loads(
                        re.sub(r",\s*([\]\}])", r"\1", inner_candidate[0])
                    )
                    parsed = inner_json
                except json.JSONDecodeError:
                    pass
        return parsed
    except json.JSONDecodeError:
        pass

    # Case 2: Retry after removing escaped chars
    try:
        cleaned = raw.replace("\\n", "").replace("\\", "")
        cleaned = re.sub(r",\s*([\]\}])", r"\1", cleaned)
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Fallback
    return {"clean_text": [raw], "normalized_text": []}


CANONICAL_MAP = {
    "display": "show",
    "view": "show",
    "see": "show",
    "buy": "order",
    "purchase": "order",
    "adhesive": "patch",
    "stickers": "patch",
    "stickes": "patch",
    "sticker": "patch",
    "patches": "patch",
    "bug": "heartbug device",
}

def canonicalize_tokens(normalizedList: list) -> list:
    canList = []
    for text in normalizedList:
        for src, dst in CANONICAL_MAP.items():
            text = re.sub(rf"\b{src}\b", dst, text)
        canList.append(text)
    return canList


# Common TLDs you expect. Add more if needed.
_TLDS = r"(com|au|net|org|io|co|app|dev|gov|edu|info|ai|uk|us)"

# detects: http(s)://..., www...., or bare domains like x.com / x.com.au
_URL_END_RE = re.compile(
    rf"""
    (                               # start group
        https?://\S+                # full URL
        | www\.\S+                  # www URL
        | \b[\w-]+(?:\.[\w-]+)+\b   # bare domain with dots
    )
    (?:\.\s*|,\s*|;\s*|\?\s*|!\s*)?$  # optional trailing punct + spaces
    """,
    re.IGNORECASE | re.VERBOSE
)

_BARE_DOMAIN_END_RE = re.compile(
    rf"""
    \b[\w-]+(?:\.[\w-]+)+\.{_TLDS}      # foo.bar.com, foo.com.au etc
    (?:\.\w+)*                         # allow extra levels like .com.au
    [\.,;!?]?$                         # optional trailing punct
    """,
    re.IGNORECASE | re.VERBOSE
)

def ends_with_urlish(text: str) -> bool:
    s = text.strip()
    # quick bail-out
    if "." not in s:
        return False
    last_chunk = s.split()[-1]  # only check last token-ish chunk
    return bool(_URL_END_RE.fullmatch(last_chunk) or _BARE_DOMAIN_END_RE.fullmatch(last_chunk))

def safe_parse_speakable_text(output: str):
    try:
        match = re.search(r'\{.*\}', output, re.DOTALL)
        if match:
            obj = json.loads(match.group(0))
            return obj.get("speakable_text", "")
    except Exception:
        logger.debug("JSON parse error while extracting speakable text", exc_info=True)

    return output 


_FILLERS = {
    "uh", "um", "erm", "hmm", "mm", "ah", "eh", "oh","aha",
    "uhh", "umm", "huh", "mhm", "uh-huh", "uh-uh","mm-hmm", "uhhuh"
}

_WORD_RE = re.compile(r"[A-Za-z']+")


def normalize_fillers(text: str, max_run: int = 1) -> str:
    """
    - If text contains ONLY filler words -> return empty string
    - Otherwise collapse repeated filler runs:
        "uh uh uh hello uh uh" -> "uh hello uh"
    """
    if not text or not text.strip():
        return ""

    # Extract words only
    words = [w.lower() for w in _WORD_RE.findall(text)]

    if not words:
        return ""

    if all(w in _FILLERS for w in words):
        return ""
    else:
        return text
