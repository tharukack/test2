#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import csv
import getpass
import hashlib
import http.cookiejar
import io
import json
import os
import random
import re
import statistics
import sys
import tarfile
import time
import urllib.parse
import urllib.request
import uuid
import zipfile
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_RESULTS_DIR = SCRIPT_DIR / "results"
DEFAULT_CACHE_DIR = SCRIPT_DIR / "cache"
DEFAULT_LOCAL_DATA_ROOT = SCRIPT_DIR / "datasets"
SCRIPT_STARTED_AT = time.time()

HEARTBUG_ONEDRIVE_DATASET_URLS = {
    "l2_arctic": (
        "https://heartbug5-my.sharepoint.com/:u:/g/personal/tharuka_heartbug_com_au/"
        "IQDyNg4GG73ERIm6oMY2HzDSAbgYSoLb7W7J1I2eZon792Q?e=amwysm"
    ),
    "common_voice": (
        "https://heartbug5-my.sharepoint.com/:u:/g/personal/tharuka_heartbug_com_au/"
        "IQDwYHK0FqmZTri9a-7PqbWvATRvYOhTTlWYdiyiV20vJUg?e=dJEaWd"
    ),
    "medical": (
        "https://heartbug5-my.sharepoint.com/:u:/g/personal/tharuka_heartbug_com_au/"
        "IQAmBPM7x1YFR6HMLCM5AucQAQV5z8G2eKM8_mmv10Bcrd0?e=97BBaM"
    ),
}

HEARTBUG_ONEDRIVE_SOURCE_ALIASES = {
    "common_voice": "common_voice",
    "mozilla_common_voice": "common_voice",
    "kaggle_common_voice": "common_voice",
    "medical": "medical",
    "hf_medical": "medical",
    "kaggle_medical": "medical",
    "l2_arctic": "l2_arctic",
    "l2arctic": "l2_arctic",
    "l2": "l2_arctic",
}

DEFAULT_SOURCE_MIX = [
    ("common_voice", 0.40),
    ("medical", 0.30),
    ("l2_arctic", 0.30),
]

PROVIDED_ONEDRIVE_SOURCES = tuple(HEARTBUG_ONEDRIVE_DATASET_URLS)

CRITICAL_TERMS = [
    "dizzy",
    "dizziness",
    "chest pain",
    "palpitations",
    "faint",
    "fainted",
    "shortness of breath",
    "breathless",
    "heart",
    "recording",
    "patch",
    "sticker",
    "heartbug",
]

SAMPLE_CSV_FIELDS = [
    "run_id",
    "sample_id",
    "source",
    "category",
    "accent",
    "reference_text",
    "audio_duration_s",
    "chunk_count",
    "chunk_seconds",
    "predicted_text",
    "normalized_reference",
    "normalized_prediction",
    "wer",
    "cer",
    "substitutions",
    "deletions",
    "insertions",
    "reference_words",
    "latency_ms",
    "status",
    "error",
    "critical_terms_present",
    "critical_terms_missed",
]

MANIFEST_CSV_FIELDS = [
    "run_id",
    "sample_id",
    "source",
    "split",
    "source_row_id",
    "category",
    "accent",
    "speaker_id",
    "reference_text",
    "audio_duration_s",
]

SUMMARY_CSV_FIELDS = [
    "group_type",
    "group_name",
    "count",
    "ok",
    "failed",
    "weighted_wer",
    "mean_wer",
    "cer",
    "exact_match_rate",
    "timeout_rate",
    "empty_transcript_rate",
    "critical_keyword_recall",
    "latency_p50_ms",
    "latency_p95_ms",
    "latency_max_ms",
    "wer_rating",
]


def log_step(label: str, message: str) -> None:
    elapsed = time.time() - SCRIPT_STARTED_AT
    print(f"[{elapsed:8.1f}s] [{label}] {message}", flush=True)


@dataclass
class EvalSample:
    sample_id: str
    source: str
    split: str
    source_row_id: str
    category: str
    accent: str
    speaker_id: str
    reference_text: str
    audio_path: str = ""
    audio_array: Any = None
    sample_rate: int | None = None
    audio_bytes: bytes | None = None
    audio_duration_s: float | None = None


@dataclass
class EvalResult:
    run_id: str
    sample_id: str
    source: str
    category: str
    accent: str
    reference_text: str
    audio_duration_s: float | None
    chunk_count: int | None
    chunk_seconds: float | None
    predicted_text: str
    normalized_reference: str
    normalized_prediction: str
    wer: float | None
    cer: float | None
    substitutions: int | None
    deletions: int | None
    insertions: int | None
    reference_words: int
    latency_ms: float | None
    status: str
    error: str
    critical_terms_present: str
    critical_terms_missed: str


def normalize_text(text: str) -> str:
    text = (text or "").lower()
    text = re.sub(r"['’]", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def edit_counts(reference: list[str], hypothesis: list[str]) -> tuple[int, int, int]:
    rows = len(reference) + 1
    cols = len(hypothesis) + 1
    dp = [[0] * cols for _ in range(rows)]

    for i in range(rows):
        dp[i][0] = i
    for j in range(cols):
        dp[0][j] = j

    for i in range(1, rows):
        for j in range(1, cols):
            if reference[i - 1] == hypothesis[j - 1]:
                dp[i][j] = dp[i - 1][j - 1]
            else:
                dp[i][j] = min(
                    dp[i - 1][j - 1] + 1,
                    dp[i - 1][j] + 1,
                    dp[i][j - 1] + 1,
                )

    substitutions = 0
    deletions = 0
    insertions = 0
    i = len(reference)
    j = len(hypothesis)

    while i > 0 or j > 0:
        if i > 0 and j > 0 and reference[i - 1] == hypothesis[j - 1] and dp[i][j] == dp[i - 1][j - 1]:
            i -= 1
            j -= 1
        elif i > 0 and j > 0 and dp[i][j] == dp[i - 1][j - 1] + 1:
            substitutions += 1
            i -= 1
            j -= 1
        elif i > 0 and dp[i][j] == dp[i - 1][j] + 1:
            deletions += 1
            i -= 1
        elif j > 0 and dp[i][j] == dp[i][j - 1] + 1:
            insertions += 1
            j -= 1
        else:
            break

    return substitutions, deletions, insertions


def score_transcript(reference_text: str, predicted_text: str) -> dict[str, Any]:
    normalized_reference = normalize_text(reference_text)
    normalized_prediction = normalize_text(predicted_text)
    reference_words = normalized_reference.split()
    predicted_words = normalized_prediction.split()
    substitutions, deletions, insertions = edit_counts(reference_words, predicted_words)
    reference_word_count = len(reference_words)

    if reference_word_count == 0:
        wer = 0.0 if not predicted_words else 1.0
    else:
        wer = (substitutions + deletions + insertions) / reference_word_count

    reference_chars = list(normalized_reference.replace(" ", ""))
    predicted_chars = list(normalized_prediction.replace(" ", ""))
    char_subs, char_dels, char_ins = edit_counts(reference_chars, predicted_chars)
    cer = 0.0 if not reference_chars and not predicted_chars else (
        (char_subs + char_dels + char_ins) / max(1, len(reference_chars))
    )

    present, missed = critical_term_status(normalized_reference, normalized_prediction)

    return {
        "normalized_reference": normalized_reference,
        "normalized_prediction": normalized_prediction,
        "wer": wer,
        "cer": cer,
        "substitutions": substitutions,
        "deletions": deletions,
        "insertions": insertions,
        "reference_words": reference_word_count,
        "critical_terms_present": ";".join(present),
        "critical_terms_missed": ";".join(missed),
    }


def contains_normalized_term(text: str, term: str) -> bool:
    normalized_term = normalize_text(term)
    if not normalized_term:
        return False
    return re.search(rf"(?:^|\s){re.escape(normalized_term)}(?:\s|$)", text) is not None


def critical_term_status(normalized_reference: str, normalized_prediction: str) -> tuple[list[str], list[str]]:
    present = []
    missed = []
    for term in CRITICAL_TERMS:
        if contains_normalized_term(normalized_reference, term):
            present.append(term)
            if not contains_normalized_term(normalized_prediction, term):
                missed.append(term)
    return present, missed


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    sorted_values = sorted(values)
    k = (len(sorted_values) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(sorted_values) - 1)
    if f == c:
        return sorted_values[f]
    return sorted_values[f] + (sorted_values[c] - sorted_values[f]) * (k - f)


def wer_rating(wer: float | None) -> str:
    if wer is None:
        return "No Data"
    if wer < 0.05:
        return "Excellent"
    if wer < 0.10:
        return "Very Good"
    if wer < 0.15:
        return "Acceptable"
    return "Requires Improvement"


def fmt_number(value: Any, digits: int = 4) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def fmt_percent(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.2%}"


def fmt_ms(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.1f}"


def module_available(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


def parquet_engine_available() -> bool:
    return module_available("pyarrow") or module_available("fastparquet")


def make_tqdm(iterable: Any, **kwargs: Any) -> Any:
    try:
        from tqdm import tqdm

        return tqdm(iterable, **kwargs)
    except Exception:
        return iterable


def load_dataset_module() -> tuple[Any, Any] | tuple[None, None]:
    try:
        from datasets import Audio, load_dataset

        return Audio, load_dataset
    except Exception:
        return None, None


def env_truthy(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "y", "on"}


def env_hf_token() -> str:
    return (
        os.getenv("HF_TOKEN")
        or os.getenv("HUGGINGFACE_HUB_TOKEN")
        or os.getenv("HUGGING_FACE_HUB_TOKEN")
        or ""
    ).strip()


def current_hf_token(args: argparse.Namespace) -> str:
    return ((getattr(args, "hf_token", "") or "").strip() or env_hf_token()).strip()


def load_dataset_with_optional_token(
    load_dataset: Callable[..., Any],
    dataset_name: str,
    config: str | None,
    split: str,
    hf_token: str,
) -> Any:
    kwargs: dict[str, Any] = {
        "split": split,
        "streaming": True,
    }
    if hf_token:
        kwargs["token"] = hf_token

    try:
        if config:
            return load_dataset(dataset_name, config, **kwargs)
        return load_dataset(dataset_name, **kwargs)
    except TypeError as exc:
        # Older datasets versions used use_auth_token. Keep this fallback for
        # developer machines that have not upgraded yet.
        if hf_token and "token" in str(exc):
            kwargs.pop("token", None)
            kwargs["use_auth_token"] = hf_token
            if config:
                return load_dataset(dataset_name, config, **kwargs)
            return load_dataset(dataset_name, **kwargs)
        raise


def extract_first_text(row: dict[str, Any], fields: list[str]) -> str:
    for field in fields:
        value = row.get(field)
        if value is None:
            continue
        try:
            if value != value:
                continue
        except Exception:
            pass
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)):
            return str(value)
    return ""


def extract_first_metadata(row: dict[str, Any], fields: list[str]) -> str:
    value = extract_first_text(row, fields)
    return value if value else ""


def coerce_audio_bytes(value: Any) -> bytes | None:
    if value is None:
        return None
    if isinstance(value, bytes):
        return value
    if isinstance(value, bytearray):
        return bytes(value)
    if isinstance(value, memoryview):
        return value.tobytes()
    return None


def extract_hf_audio(row: dict[str, Any]) -> dict[str, Any] | None:
    audio_fields = [
        "audio",
        "speech",
        "file",
        "path",
        "audio_path",
        "file_path",
        "filename",
        "file_name",
    ]
    for field in audio_fields:
        if field not in row:
            continue
        value = row.get(field)
        if isinstance(value, dict):
            array = value.get("array")
            sampling_rate = value.get("sampling_rate")
            path = value.get("path")
            raw_bytes = coerce_audio_bytes(value.get("bytes"))
            if array is not None:
                return {"audio_array": array, "sample_rate": sampling_rate, "audio_path": path or ""}
            if raw_bytes:
                return {"audio_bytes": raw_bytes, "sample_rate": sampling_rate, "audio_path": path or ""}
            if path:
                return {"audio_path": path, "sample_rate": sampling_rate}
        else:
            raw_bytes = coerce_audio_bytes(value)
            if raw_bytes:
                return {"audio_bytes": raw_bytes, "sample_rate": row_sample_rate(row), "audio_path": ""}
            if field in {"audio", "speech"} and value is not None and not isinstance(value, str):
                return {"audio_array": value, "sample_rate": row_sample_rate(row), "audio_path": ""}
        if isinstance(value, str) and value.strip():
            return {"audio_path": value.strip(), "sample_rate": None}
    return None


def row_sample_rate(row: dict[str, Any]) -> int | None:
    for field in ["sampling_rate", "sample_rate", "sr", "audio_sampling_rate"]:
        value = row.get(field)
        try:
            if value is not None and str(value).strip():
                return int(float(value))
        except Exception:
            pass

    for field in ["audio", "speech"]:
        value = row.get(field)
        if isinstance(value, dict):
            try:
                sampling_rate = value.get("sampling_rate")
                if sampling_rate is not None:
                    return int(float(sampling_rate))
            except Exception:
                pass
    return None


def row_duration_s(row: dict[str, Any], audio_payload: dict[str, Any] | None) -> float | None:
    for field in ["duration", "duration_s", "seconds", "length"]:
        value = row.get(field)
        try:
            if value is not None and str(value).strip():
                return float(value)
        except Exception:
            pass

    if audio_payload and audio_payload.get("audio_array") is not None and audio_payload.get("sample_rate"):
        try:
            return len(audio_payload["audio_array"]) / float(audio_payload["sample_rate"])
        except Exception:
            return None
    return None


def load_hf_samples(
    *,
    dataset_name: str,
    config: str | None,
    splits: list[str],
    count: int,
    source_label: str,
    category: str,
    notes: list[str],
    text_fields: list[str] | None = None,
    accent_fields: list[str] | None = None,
    speaker_fields: list[str] | None = None,
    seed: int = 0,
) -> list[EvalSample]:
    if count <= 0:
        return []

    Audio, load_dataset = load_dataset_module()
    if load_dataset is None or Audio is None:
        notes.append(f"{source_label}: skipped because Python package 'datasets' is not installed.")
        return []

    text_fields = text_fields or [
        "transcription",
        "sentence",
        "text",
        "transcript",
        "phrase",
        "prompt",
        "normalized_text",
    ]
    accent_fields = accent_fields or ["accent", "dialect", "locale", "language", "speaker_accent"]
    speaker_fields = speaker_fields or ["client_id", "speaker_id", "speaker", "user_id", "reader_id"]

    samples: list[EvalSample] = []
    rng = random.Random(seed)
    last_error = ""
    hf_token = env_hf_token()

    for split in splits:
        try:
            dataset = load_dataset_with_optional_token(load_dataset, dataset_name, config, split, hf_token)
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            continue

        for audio_col in ["audio", "speech"]:
            try:
                dataset = dataset.cast_column(audio_col, Audio(sampling_rate=16000))
                break
            except Exception:
                pass

        max_rows = max(count * 80, 500)
        row_index = 0
        try:
            for row in dataset:
                row_index += 1
                if row_index > max_rows:
                    break

                if not isinstance(row, dict):
                    continue

                reference_text = extract_first_text(row, text_fields)
                audio_payload = extract_hf_audio(row)
                if not reference_text or not audio_payload:
                    continue

                samples.append(
                    EvalSample(
                        sample_id=f"{source_label}_{split}_{row_index}",
                        source=source_label,
                        split=split,
                        source_row_id=str(row.get("id") or row.get("path") or row_index),
                        category=category,
                        accent=extract_first_metadata(row, accent_fields),
                        speaker_id=extract_first_metadata(row, speaker_fields),
                        reference_text=reference_text,
                        audio_path=audio_payload.get("audio_path") or "",
                        audio_array=audio_payload.get("audio_array"),
                        sample_rate=audio_payload.get("sample_rate"),
                        audio_bytes=audio_payload.get("audio_bytes"),
                        audio_duration_s=row_duration_s(row, audio_payload),
                    )
                )
                if len(samples) >= count:
                    break
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"

        if len(samples) >= count:
            break

    if samples:
        rng.shuffle(samples)
        selected = samples[:count]
        notes.append(f"{source_label}: loaded {len(selected)} sample(s) from {dataset_name}.")
        return selected

    notes.append(f"{source_label}: no samples loaded from {dataset_name}. Last error: {last_error or 'none'}")
    return []


def load_local_common_voice(root: Path, count: int, notes: list[str], seed: int) -> list[EvalSample]:
    if count <= 0:
        return []
    if not root.exists():
        notes.append(f"common_voice: local root not found: {root}")
        return []

    candidate_tsvs = [
        root / "validated.tsv",
        root / "test.tsv",
        root / "dev.tsv",
        root / "train.tsv",
    ]
    tsvs = [path for path in candidate_tsvs if path.exists()]
    if not tsvs:
        tsvs = sorted(root.glob("*.tsv"))
    if not tsvs:
        notes.append(f"common_voice: no TSV metadata files found under {root}.")
        return []

    rows: list[EvalSample] = []
    for tsv_path in tsvs:
        split = tsv_path.stem
        with tsv_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            for index, row in enumerate(reader, start=1):
                reference_text = (row.get("sentence") or row.get("text") or "").strip()
                audio_name = (row.get("path") or row.get("filename") or "").strip()
                if not reference_text or not audio_name:
                    continue
                audio_path = root / "clips" / audio_name
                if not audio_path.exists():
                    audio_path = root / audio_name
                if not audio_path.exists():
                    continue
                rows.append(
                    EvalSample(
                        sample_id=f"common_voice_local_{split}_{index}",
                        source="common_voice_local",
                        split=split,
                        source_row_id=audio_name,
                        category="general_common_voice",
                        accent=(row.get("accent") or row.get("locale") or "").strip(),
                        speaker_id=(row.get("client_id") or "").strip(),
                        reference_text=reference_text,
                        audio_path=str(audio_path),
                    )
                )

    rng = random.Random(seed)
    rng.shuffle(rows)
    selected = rows[:count]
    notes.append(f"common_voice: loaded {len(selected)} sample(s) from local root {root}.")
    return selected


def load_common_voice_compatible(count: int, args: argparse.Namespace, notes: list[str]) -> list[EvalSample]:
    if args.common_voice_root:
        samples = load_local_common_voice(Path(args.common_voice_root), count, notes, args.seed)
        if samples:
            return samples

    for folder in local_source_dirs(
        args,
        "common_voice",
        "mozilla_common_voice",
        "common_voice_au",
        "common_voice_en_au",
        "commonvoice-v24_en-AU",
        "commonvoice-v24_en_au",
    ):
        samples = load_local_common_voice(folder, count, notes, args.seed)
        if samples:
            return samples
        samples = scan_csv_audio_dataset(
            root=folder,
            count=count,
            source_label="local_common_voice",
            category="general_common_voice",
            notes=notes,
            seed=args.seed,
            text_fields=["sentence", "text", "transcription", "transcript", "phrase", "prompt"],
        )
        if samples:
            return samples

    if args.local_only:
        notes.append("common_voice: --local-only enabled; skipping online Common Voice fallbacks.")
        return []

    samples = load_hf_samples(
        dataset_name="DTU54DL/common-accent",
        config=None,
        splits=["train", "test", "validation"],
        count=count,
        source_label="common_voice_compatible_common_accent",
        category="general_common_voice",
        notes=notes,
        text_fields=["sentence", "text", "transcription", "transcript"],
        accent_fields=["accent", "label", "locale", "dialect"],
        speaker_fields=["speaker_id", "client_id"],
        seed=args.seed,
    )
    if samples:
        notes.append("common_voice: used Common Voice-compatible Hugging Face common-accent source.")
        return samples

    samples = load_hf_samples(
        dataset_name="fsicoli/common_voice_17_0",
        config="en",
        splits=["validation", "test", "train"],
        count=count,
        source_label="common_voice_hf_archive",
        category="general_common_voice",
        notes=notes,
        text_fields=["sentence", "text", "transcription", "transcript"],
        accent_fields=["accent", "locale"],
        speaker_fields=["client_id", "speaker_id"],
        seed=args.seed,
    )
    if samples:
        notes.append("common_voice: used unofficial Hugging Face Common Voice 17 archive.")
        return samples

    if args.enable_kaggle_common_voice:
        samples = load_kaggle_common_voice(count, args, notes)
        if samples:
            return samples
    else:
        notes.append(
            "common_voice: Kaggle Common Voice is disabled for the provided OneDrive-only evaluator."
        )

    notes.append("common_voice: no samples found in the provided OneDrive Common Voice archive.")
    return []


def kaggle_credentials_available() -> bool:
    if os.getenv("KAGGLE_USERNAME") and os.getenv("KAGGLE_KEY"):
        return True
    return (Path.home() / ".kaggle" / "kaggle.json").exists()


def download_kaggle_dataset(slug: str, target_dir: Path, notes: list[str]) -> bool:
    if not kaggle_credentials_available():
        notes.append(f"{slug}: skipped because Kaggle credentials are not configured.")
        return False
    try:
        from kaggle.api.kaggle_api_extended import KaggleApi
    except Exception as exc:
        notes.append(f"{slug}: skipped because Python package 'kaggle' is not installed: {exc}")
        return False

    target_dir.mkdir(parents=True, exist_ok=True)
    marker = target_dir / ".downloaded"
    if marker.exists():
        notes.append(f"{slug}: using existing Kaggle cache at {target_dir}.")
        return True

    try:
        api = KaggleApi()
        api.authenticate()
        notes.append(f"{slug}: downloading Kaggle dataset to {target_dir}.")
        api.dataset_download_files(slug, path=str(target_dir), unzip=True, quiet=False)
        marker.write_text(str(time.time()), encoding="utf-8")
        return True
    except Exception as exc:
        notes.append(f"{slug}: Kaggle download failed: {type(exc).__name__}: {exc}")
        return False


def onedrive_api_download_url(url: str) -> str:
    encoded = base64.urlsafe_b64encode(url.encode("utf-8")).decode("ascii").rstrip("=")
    return f"https://api.onedrive.com/v1.0/shares/u!{encoded}/root/content"


def url_with_download_param(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    query = [
        ("download", "1"),
        *[
            (key, value)
            for key, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
            if key.lower() != "download"
        ],
    ]
    return urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(query)))


def onedrive_candidate_urls(url: str) -> list[str]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "file":
        return [url]

    candidates = [url_with_download_param(url), onedrive_api_download_url(url), url]
    deduped = []
    seen = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        deduped.append(candidate)
    return deduped


def download_file(url: str, target_path: Path) -> None:
    cookie_jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar))
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; bugsy-asr-eval/1.0)",
        },
    )
    target_path.parent.mkdir(parents=True, exist_ok=True)
    log_step("download", f"Opening dataset archive download to {target_path.name}.")
    with opener.open(request, timeout=120) as response:
        total = int(response.headers.get("Content-Length") or 0)
        if total:
            log_step("download", f"Expected archive size: {total / (1024 * 1024):.1f} MB.")
        else:
            log_step("download", "Archive size is unknown; streaming until complete.")
        downloaded = 0
        next_log = 50 * 1024 * 1024
        with target_path.open("wb") as fh:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
                downloaded += len(chunk)
                if downloaded >= next_log:
                    total_text = f" / {total / (1024 * 1024):.1f} MB" if total else ""
                    log_step("download", f"Downloaded {downloaded / (1024 * 1024):.1f} MB{total_text}.")
                    next_log += 50 * 1024 * 1024
        log_step("download", f"Finished download: {downloaded / (1024 * 1024):.1f} MB.")


def archive_is_supported(path: Path) -> bool:
    return tarfile.is_tarfile(path) or zipfile.is_zipfile(path)


def safe_extract_tar(archive_path: Path, target_dir: Path) -> None:
    target_dir = target_dir.resolve()
    with tarfile.open(archive_path, "r:*") as tf:
        for member in tf.getmembers():
            member_path = (target_dir / member.name).resolve()
            if target_dir != member_path and target_dir not in member_path.parents:
                raise RuntimeError(f"Unsafe archive path: {member.name}")
        try:
            tf.extractall(target_dir, filter="data")
        except TypeError:
            tf.extractall(target_dir)


def safe_extract_zip(archive_path: Path, target_dir: Path) -> None:
    target_dir = target_dir.resolve()
    with zipfile.ZipFile(archive_path) as zf:
        for member in zf.namelist():
            member_path = (target_dir / member).resolve()
            if target_dir != member_path and target_dir not in member_path.parents:
                raise RuntimeError(f"Unsafe archive path: {member}")
        zf.extractall(target_dir)


def extract_archive(archive_path: Path, target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    if tarfile.is_tarfile(archive_path):
        safe_extract_tar(archive_path, target_dir)
        return
    if zipfile.is_zipfile(archive_path):
        safe_extract_zip(archive_path, target_dir)
        return
    raise RuntimeError(f"Unsupported or invalid archive: {archive_path}")


def parse_onedrive_urls(value: str) -> list[str]:
    return [part.strip() for part in re.split(r"[\n,]+", value or "") if part.strip()]


def heartbug_onedrive_urls_for_sources(sources_value: str) -> list[str]:
    urls: list[str] = []
    seen_keys: set[str] = set()
    for source in parse_sources(sources_value):
        key = HEARTBUG_ONEDRIVE_SOURCE_ALIASES.get(source)
        if not key or key in seen_keys:
            continue
        seen_keys.add(key)
        urls.append(HEARTBUG_ONEDRIVE_DATASET_URLS[key])
    return urls


def configured_onedrive_urls(args: argparse.Namespace) -> list[str]:
    urls = parse_onedrive_urls(args.onedrive_url)
    if getattr(args, "use_heartbug_onedrive_links", False):
        urls.extend(heartbug_onedrive_urls_for_sources(args.sources))

    deduped: list[str] = []
    seen: set[str] = set()
    for url in urls:
        if url in seen:
            continue
        seen.add(url)
        deduped.append(url)
    return deduped


def prepare_one_onedrive_archive(url: str, args: argparse.Namespace, notes: list[str]) -> None:
    target_dir = Path(args.local_data_root)
    target_dir.mkdir(parents=True, exist_ok=True)
    url_hash = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
    marker = target_dir / f".onedrive_{url_hash}.extracted"
    archive_path = target_dir / f"onedrive_dataset_{url_hash}.tar.gz"

    if marker.exists() and not args.force_onedrive_download:
        log_step("onedrive", f"Using existing extracted archive for link {url_hash} at {target_dir}.")
        notes.append(f"onedrive: using existing extracted dataset for link {url_hash} at {target_dir}.")
        return

    last_error = ""
    candidates = onedrive_candidate_urls(url)
    log_step("onedrive", f"Preparing archive link {url_hash}; trying {len(candidates)} download URL form(s).")
    for index, candidate_url in enumerate(candidates, start=1):
        temp_path = archive_path.with_suffix(archive_path.suffix + ".part")
        try:
            if temp_path.exists():
                temp_path.unlink()
            log_step("onedrive", f"Downloading archive {url_hash} using candidate {index}/{len(candidates)}.")
            download_file(candidate_url, temp_path)
            if not archive_is_supported(temp_path):
                raise RuntimeError("downloaded file is not a valid tar/zip archive")
            temp_path.replace(archive_path)
            log_step("extract", f"Extracting archive {archive_path.name} to {target_dir}.")
            extract_archive(archive_path, target_dir)
            marker.write_text(
                json.dumps({"url_sha1": url_hash, "archive": str(archive_path), "ts": time.time()}, indent=2),
                encoding="utf-8",
            )
            log_step("onedrive", f"Archive {url_hash} is ready at {target_dir}.")
            notes.append(f"onedrive: downloaded and extracted dataset archive {url_hash} into {target_dir}.")
            return
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            log_step("onedrive", f"Candidate {index}/{len(candidates)} failed for {url_hash}: {last_error}")
            if temp_path.exists():
                temp_path.unlink()
            continue

    raise RuntimeError(
        "Failed to download/extract OneDrive dataset archive. "
        "Make sure the link allows anonymous download of the tar/zip file. "
        f"Last error: {last_error}"
    )


def prepare_onedrive_dataset(args: argparse.Namespace, notes: list[str]) -> None:
    urls = configured_onedrive_urls(args)
    if not urls:
        log_step("onedrive", "No OneDrive dataset links configured.")
        return

    log_step("onedrive", f"Preparing {len(urls)} provided OneDrive archive(s).")
    for url in urls:
        prepare_one_onedrive_archive(url, args, notes)
    log_step("onedrive", "Finished preparing provided OneDrive archive(s).")


def find_audio_for_row(root: Path, row: dict[str, Any], audio_index: dict[str, Path]) -> Path | None:
    for field in [
        "path",
        "file",
        "filename",
        "file_name",
        "audio",
        "audio_path",
        "audio_filepath",
        "audio_file",
        "file_path",
        "clip",
        "clip_path",
        "recording",
        "recording_path",
        "wav",
    ]:
        value = str(row.get(field) or "").strip()
        if not value:
            continue
        candidates = [
            root / value,
            root / "clips" / value,
            root / "recordings" / value,
            root / "recordings" / "train" / value,
            root / "recordings" / "test" / value,
            root / "recordings" / "validate" / value,
            root / "recordings" / "validation" / value,
            root / "audio" / value,
            root / "audios" / value,
            root / "audio_files" / value,
            root / Path(value).name,
        ]
        for candidate in candidates:
            if candidate.exists() and candidate.is_file():
                return candidate
        stem = Path(value).stem.lower()
        if stem in audio_index:
            return audio_index[stem]
        name = Path(value).name.lower()
        if name in audio_index:
            return audio_index[name]
    return None


def local_source_dirs(args: argparse.Namespace, *names: str) -> list[Path]:
    root = Path(args.local_data_root)
    found: list[Path] = []
    seen: set[Path] = set()
    for name in names:
        direct = root / name
        candidates = [direct] if direct.exists() else []
        candidates.extend(path for path in root.rglob(name) if path.is_dir())
        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            found.append(candidate)
    return found


def scan_csv_audio_dataset(
    *,
    root: Path,
    count: int,
    source_label: str,
    category: str,
    notes: list[str],
    seed: int,
    text_fields: list[str] | None = None,
) -> list[EvalSample]:
    text_fields = text_fields or [
        "transcription",
        "transcription_text",
        "phrase",
        "sentence",
        "sentence_text",
        "text",
        "raw_text",
        "normalized_text",
        "transcript",
        "transcript_text",
        "raw_transcription",
        "normalized_transcription",
        "prompt",
        "medical_text",
        "phrase_text",
        "prompt_text",
        "utterance",
        "utterance_text",
    ]
    audio_files = [
        path
        for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac"}
    ]
    audio_index: dict[str, Path] = {}
    for path in audio_files:
        audio_index[path.name.lower()] = path
        audio_index[path.stem.lower()] = path

    csv_paths = sorted(root.rglob("*.csv"))
    tsv_paths = sorted(root.rglob("*.tsv"))
    jsonl_paths = sorted(root.rglob("*.jsonl"))
    metadata_paths = csv_paths + tsv_paths + jsonl_paths
    rows: list[EvalSample] = []

    for metadata_path in metadata_paths:
        with metadata_path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            if metadata_path.suffix.lower() == ".jsonl":
                parsed_rows = []
                for line_number, line in enumerate(fh, start=1):
                    if not line.strip():
                        continue
                    try:
                        parsed_rows.append(json.loads(line))
                    except json.JSONDecodeError as exc:
                        notes.append(f"{source_label}: skipped malformed JSONL row {metadata_path}:{line_number}: {exc}")
                row_iter = parsed_rows
            else:
                delimiter = "\t" if metadata_path.suffix.lower() == ".tsv" else ","
                row_iter = csv.DictReader(fh, delimiter=delimiter)

            for index, row in enumerate(row_iter, start=1):
                if not isinstance(row, dict):
                    continue
                reference_text = extract_first_text(row, text_fields)
                if not reference_text:
                    continue
                audio_path = find_audio_for_row(root, row, audio_index)
                if not audio_path:
                    continue
                rows.append(
                    EvalSample(
                        sample_id=f"{source_label}_{metadata_path.stem}_{index}",
                        source=source_label,
                        split=metadata_path.stem,
                        source_row_id=str(
                            row.get("id")
                            or row.get("file_name")
                            or row.get("filename")
                            or row.get("file")
                            or row.get("path")
                            or index
                        ),
                        category=category,
                        accent=extract_first_metadata(row, ["accent", "accents", "dialect", "locale", "language"]),
                        speaker_id=extract_first_metadata(row, ["speaker_id", "speaker", "client_id", "user_id"]),
                        reference_text=reference_text,
                        audio_path=str(audio_path),
                    )
                )

    rng = random.Random(seed)
    rng.shuffle(rows)
    selected = rows[:count]
    notes.append(f"{source_label}: scanned local folder {root} and selected {len(selected)} sample(s).")
    return selected


def extract_parquet_audio(
    root: Path,
    parquet_dir: Path,
    row: dict[str, Any],
    audio_index: dict[str, Path],
) -> dict[str, Any] | None:
    payload = extract_hf_audio(row)
    if not payload:
        for field in ["audio_bytes", "bytes", "wav_bytes"]:
            raw_bytes = coerce_audio_bytes(row.get(field))
            if raw_bytes:
                payload = {"audio_bytes": raw_bytes, "sample_rate": row_sample_rate(row), "audio_path": ""}
                break

    if not payload:
        for field in ["audio_array", "array", "samples"]:
            value = row.get(field)
            if value is not None:
                payload = {"audio_array": value, "sample_rate": row_sample_rate(row), "audio_path": ""}
                break

    if not payload:
        return None

    audio_path = str(payload.get("audio_path") or "").strip()
    if audio_path and not payload.get("audio_bytes") and payload.get("audio_array") is None:
        path = Path(audio_path)
        if path.is_absolute() and path.exists():
            payload["audio_path"] = str(path)
            return payload

        resolved = (
            find_audio_for_row(root, {"path": audio_path}, audio_index)
            or find_audio_for_row(parquet_dir, {"path": audio_path}, audio_index)
        )
        if resolved:
            payload["audio_path"] = str(resolved)

    return payload


def split_from_parquet_path(path: Path) -> str:
    name = path.stem
    if "-" in name:
        return name.split("-", 1)[0]
    return name


def scan_parquet_audio_dataset(
    *,
    root: Path,
    count: int,
    source_label: str,
    category: str,
    notes: list[str],
    seed: int,
    text_fields: list[str] | None = None,
    accent_fields: list[str] | None = None,
    speaker_fields: list[str] | None = None,
) -> list[EvalSample]:
    if count <= 0:
        return []

    text_fields = text_fields or [
        "text",
        "sentence",
        "transcription",
        "transcript",
        "normalized_text",
        "raw_text",
        "phrase",
        "utterance",
        "utterance_text",
    ]
    accent_fields = accent_fields or [
        "speaker_native_language",
        "native_language",
        "l1",
        "accent",
        "dialect",
        "locale",
        "language",
    ]
    speaker_fields = speaker_fields or [
        "speaker_code",
        "speaker_id",
        "speaker",
        "client_id",
        "user_id",
    ]

    parquet_paths = sorted(path for path in root.rglob("*.parquet") if path.is_file())
    if not parquet_paths:
        notes.append(f"{source_label}: no Parquet files found under {root}.")
        return []

    try:
        import pandas as pd
    except Exception as exc:
        notes.append(f"{source_label}: skipped Parquet files because pandas is unavailable: {exc}")
        return []

    if not parquet_engine_available():
        notes.append(
            f"{source_label}: skipped Parquet files because no Parquet engine is installed. "
            "Install requirements-eval.txt, which includes pyarrow."
        )
        return []

    audio_files = [
        path
        for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".aac"}
    ]
    audio_index: dict[str, Path] = {}
    for path in audio_files:
        audio_index[path.name.lower()] = path
        audio_index[path.stem.lower()] = path

    rows: list[EvalSample] = []
    for parquet_path in parquet_paths:
        split = split_from_parquet_path(parquet_path)
        try:
            data_frame = pd.read_parquet(parquet_path)
        except Exception as exc:
            notes.append(f"{source_label}: failed to read {parquet_path}: {type(exc).__name__}: {exc}")
            continue

        for index, row in enumerate(data_frame.to_dict("records"), start=1):
            if not isinstance(row, dict):
                continue

            reference_text = extract_first_text(row, text_fields)
            if not reference_text:
                continue

            audio_payload = extract_parquet_audio(root, parquet_path.parent, row, audio_index)
            if not audio_payload:
                continue

            rows.append(
                EvalSample(
                    sample_id=f"{source_label}_{split}_{index}",
                    source=source_label,
                    split=split,
                    source_row_id=str(
                        row.get("id")
                        or row.get("utterance_id")
                        or row.get("audio_id")
                        or row.get("path")
                        or f"{parquet_path.name}:{index}"
                    ),
                    category=category,
                    accent=extract_first_metadata(row, accent_fields),
                    speaker_id=extract_first_metadata(row, speaker_fields),
                    reference_text=reference_text,
                    audio_path=audio_payload.get("audio_path") or "",
                    audio_array=audio_payload.get("audio_array"),
                    sample_rate=audio_payload.get("sample_rate") or row_sample_rate(row),
                    audio_bytes=audio_payload.get("audio_bytes"),
                    audio_duration_s=row_duration_s(row, audio_payload),
                )
            )

    rng = random.Random(seed)
    rng.shuffle(rows)
    selected = rows[:count]
    notes.append(f"{source_label}: scanned local Parquet folder {root} and selected {len(selected)} sample(s).")
    return selected


def load_local_scanned_source(
    *,
    args: argparse.Namespace,
    names: tuple[str, ...],
    count: int,
    source_label: str,
    category: str,
    notes: list[str],
    text_fields: list[str] | None = None,
) -> list[EvalSample]:
    for folder in local_source_dirs(args, *names):
        samples = scan_csv_audio_dataset(
            root=folder,
            count=count,
            source_label=source_label,
            category=category,
            notes=notes,
            seed=args.seed,
            text_fields=text_fields,
        )
        if samples:
            return samples
    notes.append(
        f"{source_label}: no local samples found under "
        f"{', '.join(str(Path(args.local_data_root) / name) for name in names)}."
    )
    return []


def load_local_parquet_source(
    *,
    args: argparse.Namespace,
    names: tuple[str, ...],
    count: int,
    source_label: str,
    category: str,
    notes: list[str],
    text_fields: list[str] | None = None,
    accent_fields: list[str] | None = None,
    speaker_fields: list[str] | None = None,
) -> list[EvalSample]:
    for folder in local_source_dirs(args, *names):
        samples = scan_parquet_audio_dataset(
            root=folder,
            count=count,
            source_label=source_label,
            category=category,
            notes=notes,
            seed=args.seed,
            text_fields=text_fields,
            accent_fields=accent_fields,
            speaker_fields=speaker_fields,
        )
        if samples:
            return samples
    notes.append(
        f"{source_label}: no local Parquet samples found under "
        f"{', '.join(str(Path(args.local_data_root) / name) for name in names)}."
    )
    return []


def load_kaggle_medical(count: int, args: argparse.Namespace, notes: list[str]) -> list[EvalSample]:
    target = Path(args.cache_dir) / "kaggle_medical_speech"
    if not download_kaggle_dataset("paultimothymooney/medical-speech-transcription-and-intent", target, notes):
        return []
    return scan_csv_audio_dataset(
        root=target,
        count=count,
        source_label="kaggle_medical_speech",
        category="medical",
        notes=notes,
        seed=args.seed,
        text_fields=[
            "phrase",
            "transcription",
            "transcription_text",
            "sentence",
            "text",
            "transcript",
            "medical_text",
            "phrase_text",
            "utterance",
            "utterance_text",
        ],
    )


def load_kaggle_common_voice(count: int, args: argparse.Namespace, notes: list[str]) -> list[EvalSample]:
    target = Path(args.cache_dir) / "kaggle_common_voice"
    if not download_kaggle_dataset("mozillaorg/common-voice", target, notes):
        return []
    return scan_csv_audio_dataset(
        root=target,
        count=count,
        source_label="kaggle_common_voice",
        category="general_common_voice",
        notes=notes,
        seed=args.seed,
        text_fields=["sentence", "text", "transcription", "transcript"],
    )


def load_medical_samples(count: int, args: argparse.Namespace, notes: list[str]) -> list[EvalSample]:
    samples = load_local_scanned_source(
        args=args,
        names=(
            "medical_speech",
            "medical",
            "kaggle_medical_speech",
            "Medical Speech, Transcription, and Intent",
            "medical speech transcription and intent",
            "archive",
        ),
        count=count,
        source_label="local_medical_speech",
        category="medical",
        notes=notes,
        text_fields=[
            "phrase",
            "transcription",
            "transcription_text",
            "sentence",
            "text",
            "transcript",
            "medical_text",
            "phrase_text",
            "utterance",
            "utterance_text",
        ],
    )
    if samples:
        return samples

    if args.local_only:
        notes.append("medical: --local-only enabled; skipping Kaggle and Hugging Face medical sources.")
        return []

    if kaggle_credentials_available():
        samples = load_kaggle_medical(count, args, notes)
    else:
        notes.append("medical: Kaggle credentials not found; using Hugging Face medical source if available.")

    if samples:
        return samples

    samples = load_hf_samples(
        dataset_name="Shamus/Medical_Speech_Transcription_and_Intent",
        config=None,
        splits=["train", "test", "validation"],
        count=count,
        source_label="hf_medical_speech",
        category="medical",
        notes=notes,
        text_fields=["transcription", "phrase", "sentence", "text", "prompt", "transcript"],
        accent_fields=["accent", "locale", "language"],
        speaker_fields=["speaker_id", "speaker", "client_id"],
        seed=args.seed,
    )
    if samples:
        return samples

    return load_hf_samples(
        dataset_name="Hani89/medical_asr_recording_dataset",
        config=None,
        splits=["train", "test", "validation"],
        count=count,
        source_label="hf_medical_asr_recording",
        category="medical",
        notes=notes,
        text_fields=["transcription", "phrase", "sentence", "text", "prompt", "transcript"],
        seed=args.seed,
    )


def load_l2_arctic(count: int, args: argparse.Namespace, notes: list[str]) -> list[EvalSample]:
    samples = load_local_parquet_source(
        args=args,
        names=("L2Arctic", "l2arctic", "l2_arctic", "l2-arctic"),
        count=count,
        source_label="local_l2_arctic",
        category="general_l2_accent",
        notes=notes,
        text_fields=["text", "sentence", "transcription", "transcript"],
        accent_fields=["speaker_native_language", "native_language", "l1", "accent", "language"],
        speaker_fields=["speaker_code", "speaker_id", "speaker"],
    )
    if samples:
        return samples

    if args.local_only:
        notes.append("l2_arctic: --local-only enabled; skipping Hugging Face L2Arctic fallback.")
        return []

    return load_hf_samples(
        dataset_name="KoelLabs/L2Arctic",
        config=None,
        splits=["scripted", "spontaneous", "train", "test", "validation"],
        count=count,
        source_label="hf_l2_arctic",
        category="general_l2_accent",
        notes=notes,
        text_fields=["text", "sentence", "transcription", "transcript"],
        accent_fields=["speaker_native_language", "native_language", "l1", "accent", "language"],
        speaker_fields=["speaker_code", "speaker_id", "speaker"],
        seed=args.seed,
    )


def load_hf_fleurs(count: int, args: argparse.Namespace, notes: list[str]) -> list[EvalSample]:
    samples = load_local_scanned_source(
        args=args,
        names=("fleurs", "hf_fleurs"),
        count=count,
        source_label="local_fleurs",
        category="general_fleurs",
        notes=notes,
        text_fields=["transcription", "sentence", "text", "transcript", "raw_text", "normalized_text"],
    )
    if samples:
        return samples
    if args.local_only:
        notes.append("hf_fleurs: --local-only enabled; skipping Hugging Face FLEURS.")
        return []

    return load_hf_samples(
        dataset_name="google/fleurs",
        config="en_us",
        splits=["test", "validation", "train"],
        count=count,
        source_label="hf_fleurs_en_us",
        category="general_fleurs",
        notes=notes,
        text_fields=["transcription", "sentence", "text"],
        accent_fields=["language", "lang_id", "locale"],
        speaker_fields=["speaker_id", "id"],
        seed=args.seed,
    )


def load_hf_english_dialects(
    count: int,
    args: argparse.Namespace,
    notes: list[str],
    source_label: str = "hf_english_dialects",
) -> list[EvalSample]:
    samples = load_local_scanned_source(
        args=args,
        names=("english_dialects", "accented_english", "general_accent"),
        count=count,
        source_label=f"local_{source_label}",
        category="general_accent",
        notes=notes,
        text_fields=["sentence", "text", "transcription", "transcript"],
    )
    if samples:
        return samples
    if args.local_only:
        notes.append(f"{source_label}: --local-only enabled; skipping Hugging Face English dialects.")
        return []

    return load_hf_samples(
        dataset_name="ylacombe/english_dialects",
        config=None,
        splits=["train", "test", "validation"],
        count=count,
        source_label=source_label,
        category="general_accent",
        notes=notes,
        text_fields=["sentence", "text", "transcription", "transcript"],
        accent_fields=["accent", "dialect", "region"],
        speaker_fields=["speaker_id", "speaker"],
        seed=args.seed,
    )


def source_loader(name: str) -> Callable[[int, argparse.Namespace, list[str]], list[EvalSample]]:
    loaders: dict[str, Callable[[int, argparse.Namespace, list[str]], list[EvalSample]]] = {
        "common_voice": load_common_voice_compatible,
        "mozilla_common_voice": load_common_voice_compatible,
        "medical": load_medical_samples,
        "hf_medical": load_medical_samples,
        "kaggle_medical": load_kaggle_medical,
        "kaggle_common_voice": load_kaggle_common_voice,
        "l2_arctic": load_l2_arctic,
        "l2arctic": load_l2_arctic,
        "l2": load_l2_arctic,
    }
    if name not in loaders:
        raise ValueError(f"Unknown source '{name}'. Valid sources: {', '.join(sorted(loaders))}")
    return loaders[name]


def parse_sources(value: str) -> list[str]:
    if not value or value.strip().lower() == "default":
        return [name for name, _ in DEFAULT_SOURCE_MIX]
    sources = [part.strip() for part in value.split(",") if part.strip()]
    if not sources:
        return [name for name, _ in DEFAULT_SOURCE_MIX]
    return sources


def canonical_provided_source(source: str) -> str | None:
    key = HEARTBUG_ONEDRIVE_SOURCE_ALIASES.get(source)
    if key in HEARTBUG_ONEDRIVE_DATASET_URLS:
        return key
    return None


def enforce_provided_onedrive_only(args: argparse.Namespace) -> None:
    custom_urls = parse_onedrive_urls(args.onedrive_url)
    if custom_urls:
        raise SystemExit(
            "Custom --onedrive-url is disabled for this evaluator. "
            "Use the built-in HeartBug OneDrive links only."
        )
    if args.common_voice_root:
        raise SystemExit(
            "--common-voice-root is disabled for this evaluator. "
            "Use the built-in HeartBug OneDrive Common Voice archive only."
        )

    sources = parse_sources(args.sources)
    invalid = [source for source in sources if canonical_provided_source(source) is None]
    if invalid:
        valid = ", ".join(sorted(PROVIDED_ONEDRIVE_SOURCES))
        raise SystemExit(
            "Only the provided HeartBug OneDrive sources are allowed. "
            f"Invalid source(s): {', '.join(invalid)}. Valid sources: {valid}."
        )

    args.onedrive_url = ""
    args.use_heartbug_onedrive_links = True
    args.local_only = True
    args.common_voice_root = ""
    args.enable_kaggle_common_voice = False


def allocate_counts(limit: int, sources: list[str], use_default_mix: bool) -> dict[str, int]:
    if limit <= 0:
        return {}

    if use_default_mix:
        raw = {name: limit * ratio for name, ratio in DEFAULT_SOURCE_MIX if name in sources}
    else:
        raw = {name: limit / len(sources) for name in sources}

    allocations = {name: int(value) for name, value in raw.items()}
    allocated = sum(allocations.values())
    remainders = sorted(((raw[name] - allocations[name], name) for name in raw), reverse=True)
    for _, name in remainders:
        if allocated >= limit:
            break
        allocations[name] += 1
        allocated += 1

    return allocations


def dedupe_samples(samples: list[EvalSample]) -> list[EvalSample]:
    seen: set[tuple[str, str, str]] = set()
    deduped: list[EvalSample] = []
    for sample in samples:
        key = (sample.source, sample.source_row_id, normalize_text(sample.reference_text))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(sample)
    return deduped


def load_eval_samples(args: argparse.Namespace) -> tuple[list[EvalSample], list[str]]:
    notes: list[str] = []
    log_step("mode", "Using provided HeartBug OneDrive archives only.")
    log_step("mode", "Remote Hugging Face and Kaggle dataset fallbacks are disabled.")
    log_step("phase 1/4", "Preparing provided OneDrive datasets.")
    prepare_onedrive_dataset(args, notes)
    sources = parse_sources(args.sources)
    use_default_mix = args.sources.strip().lower() in {"", "default"}
    allocations = allocate_counts(args.limit, sources, use_default_mix)
    selected: list[EvalSample] = []

    log_step("phase 2/4", "Checking source availability.")
    print(f"Python datasets package: {'available' if module_available('datasets') else 'missing'}")
    print(f"Parquet engine: {'available' if parquet_engine_available() else 'missing'}")
    print("Hugging Face remote downloads: disabled")
    print("Kaggle remote downloads: disabled")
    print(f"Local data root: {args.local_data_root}")
    print(f"Local only: {args.local_only}")
    print(f"HeartBug OneDrive links: {'enabled' if args.use_heartbug_onedrive_links else 'disabled'}")
    print(f"OneDrive dataset link(s): {len(configured_onedrive_urls(args)) or 'not provided'}")
    print(f"Allowed sources: {', '.join(PROVIDED_ONEDRIVE_SOURCES)}")
    print(f"Requested sources: {', '.join(sources)}")
    print(f"Sample allocation: {allocations}")

    log_step("phase 3/4", "Loading samples from extracted OneDrive datasets.")
    for source_name, target_count in allocations.items():
        if target_count <= 0:
            continue
        log_step("load", f"{source_name}: loading target {target_count} sample(s).")
        try:
            loaded = source_loader(source_name)(target_count, args, notes)
        except Exception as exc:
            notes.append(f"{source_name}: loader failed: {type(exc).__name__}: {exc}")
            loaded = []
        log_step("load", f"{source_name}: loaded {len(loaded)} sample(s).")
        selected.extend(loaded)

    before_dedupe = len(selected)
    selected = dedupe_samples(selected)
    log_step("load", f"Deduped loaded samples: {before_dedupe} -> {len(selected)}.")
    deficit = args.limit - len(selected)
    if deficit > 0:
        notes.append(
            f"selection: initial source mix was short by {deficit} sample(s); "
            "attempting fallback fill from provided OneDrive sources only."
        )
        fallback_sources = list(dict.fromkeys([*sources, "l2_arctic", "medical", "common_voice"]))
        for fallback in fallback_sources:
            if len(selected) >= args.limit:
                break
            if canonical_provided_source(fallback) is None:
                continue
            needed = args.limit - len(selected)
            log_step("load", f"{fallback}: fallback loading up to {needed} sample(s).")
            try:
                loaded = source_loader(fallback)(needed, args, notes)
            except Exception as exc:
                notes.append(f"{fallback}: fallback loader failed: {type(exc).__name__}: {exc}")
                loaded = []
            before_fallback_dedupe = len(selected) + len(loaded)
            selected = dedupe_samples(selected + loaded)
            log_step(
                "load",
                f"{fallback}: fallback loaded {len(loaded)}; deduped total {before_fallback_dedupe} -> {len(selected)}.",
            )

    if len(selected) > args.limit:
        rng = random.Random(args.seed)
        rng.shuffle(selected)
        selected = selected[: args.limit]
        log_step("load", f"Shuffled and trimmed loaded samples to requested limit {args.limit}.")

    if not selected:
        raise RuntimeError(
            "No public audio samples could be loaded from the provided HeartBug OneDrive archives. "
            "Check the OneDrive links, extraction markers, and local dataset folder."
        )

    if len(selected) < args.limit:
        notes.append(f"selection: requested {args.limit} sample(s), but only {len(selected)} could be loaded.")

    log_step("load", f"Selected {len(selected)} sample(s) for evaluation.")
    return selected, notes


def resample_array(audio_array: Any, sample_rate: int | None, target_rate: int = 16000) -> tuple[Any, int]:
    import numpy as np

    arr = np.asarray(audio_array, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)

    if not sample_rate or int(sample_rate) == target_rate:
        return arr, target_rate

    try:
        import librosa

        arr = librosa.resample(arr, orig_sr=int(sample_rate), target_sr=target_rate)
        return arr.astype(np.float32), target_rate
    except Exception as exc:
        raise RuntimeError(f"Audio sample rate is {sample_rate}; install librosa for resampling: {exc}") from exc


def sample_to_audio_array(sample: EvalSample) -> tuple[Any, int]:
    import soundfile as sf

    audio_array = None
    sample_rate = sample.sample_rate

    if sample.audio_array is not None:
        audio_array = sample.audio_array
    elif sample.audio_bytes is not None:
        audio_array, sample_rate = sf.read(io.BytesIO(sample.audio_bytes), dtype="float32", always_2d=False)
    elif sample.audio_path:
        path = Path(sample.audio_path)
        if not path.exists():
            raise FileNotFoundError(f"Audio path not found: {path}")
        try:
            import librosa

            audio_array, sample_rate = librosa.load(str(path), sr=16000, mono=True)
        except Exception as exc:
            raise RuntimeError(f"Failed to decode local audio {path}: {exc}") from exc
    else:
        raise ValueError("Sample has no audio payload.")

    audio_array, sample_rate = resample_array(audio_array, sample_rate, target_rate=16000)
    return audio_array, sample_rate


def audio_array_to_pcm16(audio_array: Any) -> bytes:
    import numpy as np

    arr = np.asarray(audio_array, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)
    arr = np.nan_to_num(arr, nan=0.0, posinf=1.0, neginf=-1.0)
    arr = np.clip(arr, -1.0, 1.0)
    return (arr * 32767.0).astype("<i2").tobytes()


def split_pcm16_chunks(pcm: bytes, chunk_seconds: float) -> list[bytes]:
    if chunk_seconds <= 0:
        return [pcm] if pcm else []

    sample_width_bytes = 2
    bytes_per_second = 16000 * sample_width_bytes
    chunk_size = max(sample_width_bytes, int(bytes_per_second * chunk_seconds))
    chunk_size -= chunk_size % sample_width_bytes
    return [pcm[i : i + chunk_size] for i in range(0, len(pcm), chunk_size) if pcm[i : i + chunk_size]]


def sample_to_pcm_chunks(sample: EvalSample, chunk_seconds: float) -> tuple[list[bytes], float]:
    audio_array, sample_rate = sample_to_audio_array(sample)
    pcm = audio_array_to_pcm16(audio_array)
    audio_duration_s = len(pcm) / float(sample_rate * 2)
    chunks = split_pcm16_chunks(pcm, chunk_seconds)
    if not chunks:
        raise ValueError("Sample decoded to empty audio.")
    return chunks, audio_duration_s


def current_stream_id(redis_client: Any, stream: str) -> str:
    try:
        latest = redis_client.xrevrange(stream, count=1)
    except Exception:
        return "0-0"
    if not latest:
        return "0-0"
    return latest[0][0]


def transcribe_sample(redis_client: Any, sample: EvalSample, args: argparse.Namespace) -> tuple[str, float, int, float]:
    chunks, audio_duration_s = sample_to_pcm_chunks(sample, args.chunk_seconds)
    log_step(
        "audio",
        (
            f"{sample.sample_id}: decoded {audio_duration_s:.2f}s audio into "
            f"{len(chunks)} chunk(s) at chunk_seconds={args.chunk_seconds}."
        ),
    )
    session_id = f"asr-eval-{uuid.uuid4()}"
    utterance_id = str(uuid.uuid4())
    final_chunk_index = len(chunks) - 1
    last_output_id = current_stream_id(redis_client, args.output_stream)

    final_chunk_sent_at: float | None = None
    for chunk_index, chunk in enumerate(chunks):
        is_final = chunk_index == final_chunk_index
        message = {
            "session_id": session_id,
            "utterance_id": utterance_id,
            "chunk_index": str(chunk_index),
            "is_final": "1" if is_final else "0",
            "audio_b64": base64.b64encode(chunk).decode("utf-8"),
            "audio_format": "pcm16",
            "sample_rate": "16000",
            "channels": "1",
            "ts": str(int(time.time())),
        }
        log_step(
            "redis",
            (
                f"{sample.sample_id}: sending chunk {chunk_index + 1}/{len(chunks)} "
                f"bytes={len(chunk)} final={int(is_final)}."
            ),
        )
        redis_client.xadd(args.input_stream, message)
        if is_final:
            final_chunk_sent_at = time.perf_counter()
        elif args.real_time_chunks:
            time.sleep(len(chunk) / float(16000 * 2))

    if final_chunk_sent_at is None:
        raise ValueError("No final chunk was sent.")

    log_step("redis", f"{sample.sample_id}: final chunk sent; waiting for ASR output.")
    deadline = time.time() + args.timeout_s
    chunk_texts: dict[int, str] = {}

    while time.time() < deadline:
        response = redis_client.xread({args.output_stream: last_output_id}, count=100, block=args.read_block_ms)
        if not response:
            continue

        for _, entries in response:
            for entry_id, data in entries:
                last_output_id = entry_id
                if (
                    data.get("session_id") == session_id
                    and data.get("utterance_id") == utterance_id
                ):
                    try:
                        output_chunk_index = int(data.get("chunk_index"))
                    except Exception:
                        continue
                    chunk_texts[output_chunk_index] = data.get("text", "") or ""
                    if output_chunk_index == final_chunk_index and str(data.get("is_final", "0")) == "1":
                        latency_ms = (time.perf_counter() - final_chunk_sent_at) * 1000.0
                        text = " ".join(
                            chunk_texts.get(index, "").strip()
                            for index in range(final_chunk_index + 1)
                            if chunk_texts.get(index, "").strip()
                        ).strip()
                        log_step(
                            "redis",
                            (
                                f"{sample.sample_id}: final transcript received "
                                f"latency_ms={latency_ms:.2f} chars={len(text)}."
                            ),
                        )
                        return text, latency_ms, len(chunks), audio_duration_s

    raise TimeoutError(f"Timed out waiting for ASR output after {args.timeout_s:.1f}s.")


def result_from_sample(
    *,
    run_id: str,
    sample: EvalSample,
    predicted_text: str,
    audio_duration_s: float | None,
    chunk_count: int | None,
    chunk_seconds: float | None,
    latency_ms: float | None,
    status: str,
    error: str = "",
) -> EvalResult:
    scored = score_transcript(sample.reference_text, predicted_text)
    if status != "ok":
        scored["wer"] = None
        scored["cer"] = None
        scored["substitutions"] = None
        scored["deletions"] = None
        scored["insertions"] = None

    return EvalResult(
        run_id=run_id,
        sample_id=sample.sample_id,
        source=sample.source,
        category=sample.category,
        accent=sample.accent,
        reference_text=sample.reference_text,
        audio_duration_s=audio_duration_s,
        chunk_count=chunk_count,
        chunk_seconds=chunk_seconds,
        predicted_text=predicted_text,
        normalized_reference=scored["normalized_reference"],
        normalized_prediction=scored["normalized_prediction"],
        wer=scored["wer"],
        cer=scored["cer"],
        substitutions=scored["substitutions"],
        deletions=scored["deletions"],
        insertions=scored["insertions"],
        reference_words=scored["reference_words"],
        latency_ms=latency_ms,
        status=status,
        error=error,
        critical_terms_present=scored["critical_terms_present"],
        critical_terms_missed=scored["critical_terms_missed"],
    )


def run_asr_evaluation(samples: list[EvalSample], args: argparse.Namespace, run_id: str) -> list[EvalResult]:
    if args.dry_run:
        log_step("phase 4/4", "Dry run enabled; skipping Redis ASR.")
        return [
            result_from_sample(
                run_id=run_id,
                sample=sample,
                predicted_text="",
                audio_duration_s=None,
                chunk_count=None,
                chunk_seconds=args.chunk_seconds,
                latency_ms=None,
                status="dry_run",
                error="ASR skipped because --dry-run was provided.",
            )
            for sample in samples
        ]

    try:
        import redis
    except Exception as exc:
        raise RuntimeError(f"Python package 'redis' is not installed: {exc}") from exc

    log_step("phase 4/4", f"Connecting to Redis at {args.redis_host}:{args.redis_port}.")
    redis_client = redis.Redis(host=args.redis_host, port=args.redis_port, decode_responses=True)
    try:
        redis_client.ping()
    except Exception as exc:
        raise RuntimeError(f"Could not connect to Redis at {args.redis_host}:{args.redis_port}: {exc}") from exc

    log_step("redis", "Redis connection verified.")
    log_step("phase 4/4", "Running ASR evaluation through Redis worker.")
    results: list[EvalResult] = []
    started = time.time()
    runtime_limit_s = args.runtime_minutes * 60.0 if args.runtime_minutes else None
    progress = make_tqdm(samples, total=len(samples), desc="ASR", unit="sample")

    for sample_index, sample in enumerate(progress, start=1):
        if runtime_limit_s is not None and (time.time() - started) >= runtime_limit_s:
            log_step("asr", f"Runtime limit of {args.runtime_minutes} minute(s) reached; stopping early.")
            break

        log_step(
            "asr",
            (
                f"Starting sample {sample_index}/{len(samples)} "
                f"id={sample.sample_id} source={sample.source} category={sample.category}."
            ),
        )
        try:
            predicted_text, latency_ms, chunk_count, audio_duration_s = transcribe_sample(redis_client, sample, args)
            result = result_from_sample(
                run_id=run_id,
                sample=sample,
                predicted_text=predicted_text,
                audio_duration_s=audio_duration_s,
                chunk_count=chunk_count,
                chunk_seconds=args.chunk_seconds,
                latency_ms=latency_ms,
                status="ok",
            )
            log_step(
                "asr",
                (
                    f"Finished sample {sample.sample_id}: status=ok "
                    f"wer={fmt_percent(result.wer)} latency={fmt_ms(result.latency_ms)}."
                ),
            )
        except Exception as exc:
            status = "timeout" if isinstance(exc, TimeoutError) else "error"
            result = result_from_sample(
                run_id=run_id,
                sample=sample,
                predicted_text="",
                audio_duration_s=None,
                chunk_count=None,
                chunk_seconds=args.chunk_seconds,
                latency_ms=None,
                status=status,
                error=f"{type(exc).__name__}: {exc}",
            )
            log_step("asr", f"Finished sample {sample.sample_id}: status={status} error={result.error}.")
        results.append(result)

        if hasattr(progress, "set_postfix"):
            completed = len(results)
            failed = sum(1 for item in results if item.status != "ok")
            ok_results = [item for item in results if item.status == "ok" and item.wer is not None]
            running_wer = weighted_wer(ok_results)
            latencies = [item.latency_ms for item in ok_results if item.latency_ms is not None]
            progress.set_postfix(
                failed=failed,
                wer=fmt_percent(running_wer),
                p50_ms=fmt_ms(percentile(latencies, 50)),
                done=f"{completed}/{len(samples)}",
            )
        else:
            print(f"[{len(results)}/{len(samples)}] {result.status} {sample.sample_id}")

    return results


def weighted_wer(results: list[EvalResult]) -> float | None:
    ref_words = 0
    errors = 0
    for result in results:
        if result.status != "ok":
            continue
        if result.reference_words is None or result.substitutions is None:
            continue
        ref_words += result.reference_words
        errors += int(result.substitutions or 0) + int(result.deletions or 0) + int(result.insertions or 0)
    if ref_words <= 0:
        return None
    return errors / ref_words


def weighted_cer(results: list[EvalResult]) -> float | None:
    values = [result.cer for result in results if result.status == "ok" and result.cer is not None]
    if not values:
        return None
    return statistics.mean(values)


def critical_keyword_recall(results: list[EvalResult]) -> float | None:
    present_count = 0
    missed_count = 0
    for result in results:
        present = [term for term in result.critical_terms_present.split(";") if term]
        missed = [term for term in result.critical_terms_missed.split(";") if term]
        present_count += len(present)
        missed_count += len(missed)
    if present_count == 0:
        return None
    return (present_count - missed_count) / present_count


def summarize_results(group_type: str, group_name: str, results: list[EvalResult]) -> dict[str, Any]:
    ok_results = [result for result in results if result.status == "ok"]
    failed_count = len(results) - len(ok_results)
    wer_values = [result.wer for result in ok_results if result.wer is not None]
    latencies = [result.latency_ms for result in ok_results if result.latency_ms is not None]
    weighted = weighted_wer(ok_results)
    empty_transcripts = [result for result in ok_results if not result.normalized_prediction]
    exact_matches = [
        result
        for result in ok_results
        if result.normalized_reference == result.normalized_prediction and result.normalized_reference
    ]
    timeouts = [result for result in results if result.status == "timeout"]

    return {
        "group_type": group_type,
        "group_name": group_name,
        "count": len(results),
        "ok": len(ok_results),
        "failed": failed_count,
        "weighted_wer": weighted,
        "mean_wer": statistics.mean(wer_values) if wer_values else None,
        "cer": weighted_cer(ok_results),
        "exact_match_rate": len(exact_matches) / len(ok_results) if ok_results else None,
        "timeout_rate": len(timeouts) / len(results) if results else None,
        "empty_transcript_rate": len(empty_transcripts) / len(ok_results) if ok_results else None,
        "critical_keyword_recall": critical_keyword_recall(ok_results),
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
        "latency_max_ms": max(latencies) if latencies else None,
        "wer_rating": wer_rating(weighted),
    }


def build_summary(results: list[EvalResult]) -> dict[str, Any]:
    summary_rows = [summarize_results("overall", "overall", results)]

    for source in sorted({result.source for result in results}):
        summary_rows.append(
            summarize_results("source", source, [result for result in results if result.source == source])
        )
    for category in sorted({result.category for result in results}):
        summary_rows.append(
            summarize_results("category", category, [result for result in results if result.category == category])
        )
    for accent in sorted({result.accent for result in results if result.accent}):
        summary_rows.append(
            summarize_results("accent", accent, [result for result in results if result.accent == accent])
        )

    return {
        "overall": summary_rows[0],
        "rows": summary_rows,
    }


def manifest_row(run_id: str, sample: EvalSample) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "sample_id": sample.sample_id,
        "source": sample.source,
        "split": sample.split,
        "source_row_id": sample.source_row_id,
        "category": sample.category,
        "accent": sample.accent,
        "speaker_id": sample.speaker_id,
        "reference_text": sample.reference_text,
        "audio_duration_s": fmt_number(sample.audio_duration_s),
    }


def result_row(result: EvalResult) -> dict[str, Any]:
    row = asdict(result)
    row["audio_duration_s"] = fmt_number(result.audio_duration_s, digits=3)
    row["chunk_seconds"] = fmt_number(result.chunk_seconds, digits=3)
    row["wer"] = fmt_number(result.wer)
    row["cer"] = fmt_number(result.cer)
    row["latency_ms"] = fmt_number(result.latency_ms, digits=2)
    return row


def summary_row(row: dict[str, Any]) -> dict[str, Any]:
    formatted = dict(row)
    for key in [
        "weighted_wer",
        "mean_wer",
        "cer",
        "exact_match_rate",
        "timeout_rate",
        "empty_transcript_rate",
        "critical_keyword_recall",
    ]:
        formatted[key] = fmt_number(row.get(key))
    for key in ["latency_p50_ms", "latency_p95_ms", "latency_max_ms"]:
        formatted[key] = fmt_number(row.get(key), digits=2)
    return formatted


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def truncate(value: str, max_len: int = 120) -> str:
    value = " ".join((value or "").split())
    if len(value) <= max_len:
        return value
    return value[: max_len - 3] + "..."


def markdown_metric_row(name: str, row: dict[str, Any]) -> str:
    return (
        f"| {name} | {row['count']} | {row['ok']} | {fmt_percent(row['weighted_wer'])} | "
        f"{fmt_percent(row['cer'])} | {fmt_percent(row['exact_match_rate'])} | "
        f"{fmt_percent(row['critical_keyword_recall'])} | {fmt_ms(row['latency_p50_ms'])} | "
        f"{fmt_ms(row['latency_p95_ms'])} | {row['wer_rating']} |"
    )


def write_markdown_report(
    path: Path,
    *,
    run_id: str,
    args: argparse.Namespace,
    samples: list[EvalSample],
    results: list[EvalResult],
    summary: dict[str, Any],
    notes: list[str],
    zip_name: str,
) -> None:
    source_counts: dict[str, int] = defaultdict(int)
    for sample in samples:
        source_counts[sample.source] += 1

    source_rows = [row for row in summary["rows"] if row["group_type"] == "source"]
    category_rows = [row for row in summary["rows"] if row["group_type"] == "category"]
    accent_rows = [row for row in summary["rows"] if row["group_type"] == "accent"][:20]
    worst_results = sorted(
        [result for result in results if result.status == "ok" and result.wer is not None],
        key=lambda item: item.wer or 0,
        reverse=True,
    )[:25]
    error_results = [result for result in results if result.status != "ok"][:50]

    lines = [
        "# Public ASR Benchmark Report",
        "",
        "This report evaluates public audio samples through the Redis ASR worker. "
        "It is public benchmark evidence, not final Bugsy UAT transcription sign-off.",
        "",
        "## Run Settings",
        "",
        f"- Run ID: `{run_id}`",
        f"- Requested sample limit: `{args.limit}`",
        f"- Runtime limit minutes: `{args.runtime_minutes or 'none'}`",
        f"- Redis: `{args.redis_host}:{args.redis_port}`",
        f"- Local data root: `{args.local_data_root}`",
        f"- Local only: `{args.local_only}`",
        f"- OneDrive dataset link provided: `{bool(configured_onedrive_urls(args))}`",
        f"- OneDrive dataset link count: `{len(configured_onedrive_urls(args))}`",
        f"- HeartBug OneDrive links enabled: `{args.use_heartbug_onedrive_links}`",
        f"- Chunk seconds: `{args.chunk_seconds}`",
        f"- Real-time chunk send: `{args.real_time_chunks}`",
        f"- Latency metric: `final chunk sent -> final ASR transcript received`",
        "- Hugging Face remote downloads: `disabled`",
        "- Kaggle remote downloads: `disabled`",
        f"- Dry run: `{args.dry_run}`",
        f"- Zip bundle: `{zip_name}`",
        "",
        "## Dataset Source Breakdown",
        "",
        "| Source | Samples |",
        "| --- | ---: |",
    ]
    for source, count in sorted(source_counts.items()):
        lines.append(f"| {source} | {count} |")

    lines.extend(
        [
            "",
            "## Source Notes",
            "",
        ]
    )
    if notes:
        for note in notes:
            lines.append(f"- {note}")
    else:
        lines.append("- No source warnings or fallback notes.")

    lines.extend(
        [
            "",
            "## Overall Summary",
            "",
            "| Group | Count | OK | WER | CER | Exact Match | Critical Recall | p50 ms | p95 ms | Rating |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
            markdown_metric_row("overall", summary["overall"]),
            "",
            "## By Source",
            "",
            "| Source | Count | OK | WER | CER | Exact Match | Critical Recall | p50 ms | p95 ms | Rating |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
    )
    for row in source_rows:
        lines.append(markdown_metric_row(row["group_name"], row))

    lines.extend(
        [
            "",
            "## By Category",
            "",
            "| Category | Count | OK | WER | CER | Exact Match | Critical Recall | p50 ms | p95 ms | Rating |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
    )
    for row in category_rows:
        lines.append(markdown_metric_row(row["group_name"], row))

    if accent_rows:
        lines.extend(
            [
                "",
                "## By Accent",
                "",
                "| Accent | Count | OK | WER | CER | Exact Match | Critical Recall | p50 ms | p95 ms | Rating |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
            ]
        )
        for row in accent_rows:
            lines.append(markdown_metric_row(row["group_name"], row))

    lines.extend(
        [
            "",
            "## Worst Samples",
            "",
            "| Sample | Source | WER | Reference | Prediction | Missed Critical Terms |",
            "| --- | --- | ---: | --- | --- | --- |",
        ]
    )
    for result in worst_results:
        lines.append(
            f"| {result.sample_id} | {result.source} | {fmt_percent(result.wer)} | "
            f"{truncate(result.reference_text)} | {truncate(result.predicted_text)} | "
            f"{result.critical_terms_missed or ''} |"
        )

    if error_results:
        lines.extend(
            [
                "",
                "## Timeouts And Errors",
                "",
                "| Sample | Source | Status | Error |",
                "| --- | --- | --- | --- |",
            ]
        )
        for result in error_results:
            lines.append(f"| {result.sample_id} | {result.source} | {result.status} | {truncate(result.error, 160)} |")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_zip(zip_path: Path, files: list[Path]) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in files:
            if file_path.exists():
                zf.write(file_path, arcname=file_path.name)


def write_outputs(
    *,
    args: argparse.Namespace,
    run_id: str,
    samples: list[EvalSample],
    results: list[EvalResult],
    summary: dict[str, Any],
    notes: list[str],
) -> dict[str, Path]:
    results_dir = Path(args.results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)
    log_step("output", f"Writing evaluation outputs to {results_dir}.")

    config_path = results_dir / f"asr_eval_{run_id}_config.json"
    manifest_path = results_dir / f"asr_eval_{run_id}_manifest.csv"
    samples_path = results_dir / f"asr_eval_{run_id}_samples.csv"
    summary_path = results_dir / f"asr_eval_{run_id}_summary.csv"
    report_path = results_dir / f"asr_eval_{run_id}_report.md"
    zip_path = results_dir / f"asr_eval_{run_id}.zip"

    config = {
        "run_id": run_id,
        "limit": args.limit,
        "runtime_minutes": args.runtime_minutes,
        "sources": args.sources,
        "local_data_root": args.local_data_root,
        "local_only": args.local_only,
        "onedrive_url_provided": bool(configured_onedrive_urls(args)),
        "onedrive_url_count": len(configured_onedrive_urls(args)),
        "heartbug_onedrive_links_enabled": args.use_heartbug_onedrive_links,
        "redis_host": args.redis_host,
        "redis_port": args.redis_port,
        "input_stream": args.input_stream,
        "output_stream": args.output_stream,
        "timeout_s": args.timeout_s,
        "chunk_seconds": args.chunk_seconds,
        "real_time_chunks": args.real_time_chunks,
        "latency_ms_definition": "final chunk sent to final ASR transcript received",
        "seed": args.seed,
        "dry_run": args.dry_run,
        "hf_remote_downloads_enabled": False,
        "kaggle_remote_downloads_enabled": False,
        "source_notes": notes,
    }

    log_step("output", f"Writing config: {config_path}.")
    write_json(config_path, config)
    log_step("output", f"Writing manifest CSV: {manifest_path}.")
    write_csv(manifest_path, MANIFEST_CSV_FIELDS, [manifest_row(run_id, sample) for sample in samples])
    log_step("output", f"Writing sample results CSV: {samples_path}.")
    write_csv(samples_path, SAMPLE_CSV_FIELDS, [result_row(result) for result in results])
    log_step("output", f"Writing summary CSV: {summary_path}.")
    write_csv(summary_path, SUMMARY_CSV_FIELDS, [summary_row(row) for row in summary["rows"]])
    log_step("output", f"Writing markdown report: {report_path}.")
    write_markdown_report(
        report_path,
        run_id=run_id,
        args=args,
        samples=samples,
        results=results,
        summary=summary,
        notes=notes,
        zip_name=zip_path.name,
    )
    log_step("output", f"Writing zip bundle: {zip_path}.")
    write_zip(zip_path, [config_path, manifest_path, samples_path, summary_path, report_path])
    log_step("output", "Finished writing evaluation outputs.")

    return {
        "config": config_path,
        "manifest": manifest_path,
        "samples": samples_path,
        "summary": summary_path,
        "report": report_path,
        "zip": zip_path,
    }


def prompt_positive_int(prompt: str) -> int:
    while True:
        value = input(prompt).strip()
        if not value:
            print("Sample count is required.")
            continue
        try:
            parsed = int(value)
        except ValueError:
            print("Enter a whole number.")
            continue
        if parsed <= 0:
            print("Enter a number greater than zero.")
            continue
        return parsed


def prompt_optional_float(prompt: str) -> float | None:
    while True:
        value = input(prompt).strip()
        if not value:
            return None
        try:
            parsed = float(value)
        except ValueError:
            print("Enter a number, or leave blank for no limit.")
            continue
        if parsed <= 0:
            print("Enter a number greater than zero, or leave blank for no limit.")
            continue
        return parsed


def prompt_optional_secret(prompt: str) -> str:
    value = getpass.getpass(prompt).strip()
    return value


def apply_interactive_prompts(args: argparse.Namespace) -> None:
    if args.limit is None:
        if not sys.stdin.isatty():
            raise SystemExit("Missing --limit. Interactive prompt is only available in a terminal.")
        args.limit = prompt_positive_int("Number of audio samples to evaluate: ")

    if args.runtime_minutes is None and sys.stdin.isatty() and not args.no_runtime_prompt:
        args.runtime_minutes = prompt_optional_float("Optional runtime limit in minutes, blank for no limit: ")

    if args.hf_token:
        log_step("mode", "Ignoring --hf-token because this evaluator only uses provided OneDrive datasets.")
        args.hf_token = ""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate public ASR datasets through the Bugsy Redis ASR worker."
    )
    parser.add_argument("--limit", type=int, default=None, help="Number of audio samples to evaluate.")
    parser.add_argument("--runtime-minutes", type=float, default=None, help="Optional ASR runtime limit.")
    parser.add_argument("--no-runtime-prompt", action="store_true", help="Skip runtime prompt in interactive mode.")
    parser.add_argument("--hf-token", default="", help="Ignored. This evaluator only uses provided OneDrive datasets.")
    parser.add_argument("--no-hf-token-prompt", action="store_true", help="Kept for compatibility; HF token prompt is disabled.")
    parser.add_argument(
        "--sources",
        default="default",
        help="Comma-separated provided OneDrive sources or 'default'. Valid: common_voice, medical, l2_arctic.",
    )
    parser.add_argument(
        "--local-data-root",
        default=os.getenv("ASR_EVAL_LOCAL_DATA_ROOT", str(DEFAULT_LOCAL_DATA_ROOT)),
        help="Folder where the provided OneDrive archives are extracted.",
    )
    parser.add_argument(
        "--local-only",
        action="store_true",
        help="Always enabled by the script; only extracted OneDrive datasets under --local-data-root are used.",
    )
    parser.add_argument(
        "--onedrive-url",
        default=os.getenv("ASR_EVAL_ONEDRIVE_URL", ""),
        help="Disabled. The evaluator only uses the built-in HeartBug OneDrive links.",
    )
    parser.add_argument(
        "--use-heartbug-onedrive-links",
        action="store_true",
        default=True,
        help="Always enabled; use built-in public HeartBug OneDrive archive links matching --sources.",
    )
    parser.add_argument(
        "--force-onedrive-download",
        action="store_true",
        help="Redownload and re-extract the built-in HeartBug OneDrive archive(s) even if markers exist.",
    )
    parser.add_argument("--common-voice-root", default="", help="Disabled. Use the built-in OneDrive Common Voice archive.")
    parser.add_argument(
        "--enable-kaggle-common-voice",
        action="store_true",
        help="Disabled. Kaggle downloads are not used by this evaluator.",
    )
    parser.add_argument("--redis-host", default=os.getenv("ASR_EVAL_REDIS_HOST", "localhost"))
    parser.add_argument("--redis-port", type=int, default=int(os.getenv("ASR_EVAL_REDIS_PORT", "6380")))
    parser.add_argument("--input-stream", default=os.getenv("ASR_INPUT_STREAM_KEY", "asr:input"))
    parser.add_argument("--output-stream", default=os.getenv("ASR_OUTPUT_STREAM_KEY", "asr:output"))
    parser.add_argument("--timeout-s", type=float, default=90.0)
    parser.add_argument("--read-block-ms", type=int, default=2000)
    parser.add_argument(
        "--chunk-seconds",
        type=float,
        default=5.0,
        help="Split samples into this many seconds per PCM16 chunk. Use 0 to send one full chunk.",
    )
    parser.add_argument(
        "--real-time-chunks",
        action="store_true",
        help="Sleep between non-final chunks using chunk duration to mimic live recording timing.",
    )
    parser.add_argument("--results-dir", default=str(DEFAULT_RESULTS_DIR))
    parser.add_argument("--cache-dir", default=str(DEFAULT_CACHE_DIR))
    parser.add_argument("--run-id", default="")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--dry-run", action="store_true", help="Load samples and write reports without Redis ASR.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    apply_interactive_prompts(args)
    enforce_provided_onedrive_only(args)

    if args.limit is None or args.limit <= 0:
        print("--limit must be greater than zero.", file=sys.stderr)
        return 2
    if args.chunk_seconds < 0:
        print("--chunk-seconds must be zero or greater.", file=sys.stderr)
        return 2

    run_id = args.run_id or time.strftime("%Y%m%d_%H%M%S")

    try:
        samples, notes = load_eval_samples(args)
        print(f"\nSelected {len(samples)} sample(s) for run {run_id}.")
        results = run_asr_evaluation(samples, args, run_id)
        summary = build_summary(results)
        outputs = write_outputs(
            args=args,
            run_id=run_id,
            samples=samples,
            results=results,
            summary=summary,
            notes=notes,
        )
    except SystemExit:
        raise
    except Exception as exc:
        print(f"Evaluation failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    overall = summary["overall"]
    print("\n=== Public ASR Benchmark Summary ===")
    print(f"Run ID:        {run_id}")
    print(f"Samples:       {overall['count']}")
    print(f"OK:            {overall['ok']}")
    print(f"Failed:        {overall['failed']}")
    print(f"Weighted WER:  {fmt_percent(overall['weighted_wer'])}")
    print(f"CER:           {fmt_percent(overall['cer'])}")
    print(f"Rating:        {overall['wer_rating']}")
    print(f"Report:        {outputs['report']}")
    print(f"Zip bundle:    {outputs['zip']}")

    if args.dry_run:
        return 0
    return 0 if overall["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
