#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import csv
import getpass
import io
import json
import os
import random
import re
import statistics
import sys
import time
import uuid
import zipfile
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_RESULTS_DIR = SCRIPT_DIR / "results"
DEFAULT_CACHE_DIR = SCRIPT_DIR / "cache"

DEFAULT_SOURCE_MIX = [
    ("common_voice", 0.40),
    ("medical", 0.30),
    ("hf_fleurs", 0.20),
    ("hf_english_dialects", 0.10),
]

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
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, (int, float)):
            return str(value)
    return ""


def extract_first_metadata(row: dict[str, Any], fields: list[str]) -> str:
    value = extract_first_text(row, fields)
    return value if value else ""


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
            raw_bytes = value.get("bytes")
            if array is not None:
                return {"audio_array": array, "sample_rate": sampling_rate, "audio_path": path or ""}
            if raw_bytes:
                return {"audio_bytes": raw_bytes, "sample_rate": sampling_rate, "audio_path": path or ""}
            if path:
                return {"audio_path": path, "sample_rate": sampling_rate}
        elif isinstance(value, str) and value.strip():
            return {"audio_path": value.strip(), "sample_rate": None}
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
            "common_voice: Kaggle Common Voice was not attempted. "
            "Pass --enable-kaggle-common-voice to allow its large download."
        )

    samples = load_hf_english_dialects(count, args, notes, source_label="common_voice_fallback_english_dialects")
    if samples:
        notes.append("common_voice: official source unavailable; used English dialect fallback.")
    return samples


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


def find_audio_for_row(root: Path, row: dict[str, str], audio_index: dict[str, Path]) -> Path | None:
    for field in ["path", "file", "filename", "file_name", "audio", "audio_path", "recording", "wav"]:
        value = (row.get(field) or "").strip()
        if not value:
            continue
        candidates = [
            root / value,
            root / "clips" / value,
            root / "recordings" / value,
            root / "audio" / value,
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
        "phrase",
        "sentence",
        "text",
        "prompt",
        "transcript",
        "medical_text",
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
    metadata_paths = csv_paths + tsv_paths
    rows: list[EvalSample] = []

    for metadata_path in metadata_paths:
        delimiter = "\t" if metadata_path.suffix.lower() == ".tsv" else ","
        with metadata_path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delimiter)
            for index, row in enumerate(reader, start=1):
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
                        source_row_id=str(row.get("id") or row.get("file") or row.get("path") or index),
                        category=category,
                        accent=extract_first_metadata(row, ["accent", "dialect", "locale", "language"]),
                        speaker_id=extract_first_metadata(row, ["speaker_id", "speaker", "client_id", "user_id"]),
                        reference_text=reference_text,
                        audio_path=str(audio_path),
                    )
                )

    rng = random.Random(seed)
    rng.shuffle(rows)
    selected = rows[:count]
    notes.append(f"{source_label}: scanned {root} and selected {len(selected)} sample(s).")
    return selected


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
    samples: list[EvalSample] = []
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


def load_hf_fleurs(count: int, args: argparse.Namespace, notes: list[str]) -> list[EvalSample]:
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
        "hf_fleurs": load_hf_fleurs,
        "hf_english_dialects": load_hf_english_dialects,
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
    sources = parse_sources(args.sources)
    use_default_mix = args.sources.strip().lower() in {"", "default"}
    allocations = allocate_counts(args.limit, sources, use_default_mix)
    selected: list[EvalSample] = []

    print("[phase 1/3] Checking source availability")
    print(f"Python datasets package: {'available' if module_available('datasets') else 'missing'}")
    print(f"Hugging Face token: {'provided' if env_hf_token() else 'not provided'}")
    print(f"Kaggle credentials: {'available' if kaggle_credentials_available() else 'missing'}")
    print(f"Common Voice local root: {args.common_voice_root or 'not provided'}")

    print("\n[phase 2/3] Loading public datasets")
    for source_name, target_count in allocations.items():
        if target_count <= 0:
            continue
        print(f"Loading {target_count} sample(s) from {source_name}...")
        try:
            loaded = source_loader(source_name)(target_count, args, notes)
        except Exception as exc:
            notes.append(f"{source_name}: loader failed: {type(exc).__name__}: {exc}")
            loaded = []
        print(f"Loaded {len(loaded)} sample(s) from {source_name}.")
        selected.extend(loaded)

    selected = dedupe_samples(selected)
    deficit = args.limit - len(selected)
    if deficit > 0:
        notes.append(f"selection: initial source mix was short by {deficit} sample(s); attempting fallback fill.")
        for fallback in ["hf_fleurs", "hf_english_dialects", "medical"]:
            if len(selected) >= args.limit:
                break
            needed = args.limit - len(selected)
            print(f"Fallback loading {needed} sample(s) from {fallback}...")
            try:
                loaded = source_loader(fallback)(needed, args, notes)
            except Exception as exc:
                notes.append(f"{fallback}: fallback loader failed: {type(exc).__name__}: {exc}")
                loaded = []
            selected = dedupe_samples(selected + loaded)

    if len(selected) > args.limit:
        rng = random.Random(args.seed)
        rng.shuffle(selected)
        selected = selected[: args.limit]

    if not selected:
        raise RuntimeError(
            "No public audio samples could be loaded. Install requirements-eval.txt, configure Kaggle/Common Voice "
            "credentials if needed, or pass --common-voice-root for a local Common Voice export."
        )

    if len(selected) < args.limit:
        notes.append(f"selection: requested {args.limit} sample(s), but only {len(selected)} could be loaded.")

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
        redis_client.xadd(args.input_stream, message)
        if is_final:
            final_chunk_sent_at = time.perf_counter()
        elif args.real_time_chunks:
            time.sleep(len(chunk) / float(16000 * 2))

    if final_chunk_sent_at is None:
        raise ValueError("No final chunk was sent.")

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
        print("\n[phase 3/3] Dry run enabled; skipping Redis ASR.")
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

    redis_client = redis.Redis(host=args.redis_host, port=args.redis_port, decode_responses=True)
    try:
        redis_client.ping()
    except Exception as exc:
        raise RuntimeError(f"Could not connect to Redis at {args.redis_host}:{args.redis_port}: {exc}") from exc

    print("\n[phase 3/3] Running ASR evaluation through Redis worker")
    results: list[EvalResult] = []
    started = time.time()
    runtime_limit_s = args.runtime_minutes * 60.0 if args.runtime_minutes else None
    progress = make_tqdm(samples, total=len(samples), desc="ASR", unit="sample")

    for sample in progress:
        if runtime_limit_s is not None and (time.time() - started) >= runtime_limit_s:
            print(f"Runtime limit of {args.runtime_minutes} minute(s) reached; stopping early.")
            break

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
        f"- Chunk seconds: `{args.chunk_seconds}`",
        f"- Real-time chunk send: `{args.real_time_chunks}`",
        f"- Latency metric: `final chunk sent -> final ASR transcript received`",
        f"- Hugging Face token provided: `{bool(current_hf_token(args))}`",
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
        "hf_token_provided": bool(current_hf_token(args)),
        "source_notes": notes,
    }

    write_json(config_path, config)
    write_csv(manifest_path, MANIFEST_CSV_FIELDS, [manifest_row(run_id, sample) for sample in samples])
    write_csv(samples_path, SAMPLE_CSV_FIELDS, [result_row(result) for result in results])
    write_csv(summary_path, SUMMARY_CSV_FIELDS, [summary_row(row) for row in summary["rows"]])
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
    write_zip(zip_path, [config_path, manifest_path, samples_path, summary_path, report_path])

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
        args.hf_token = args.hf_token.strip()
        os.environ["HF_TOKEN"] = args.hf_token
    elif env_hf_token():
        args.hf_token = ""
    elif sys.stdin.isatty() and not args.no_hf_token_prompt:
        token = prompt_optional_secret("Optional Hugging Face token, blank to skip: ")
        if token:
            args.hf_token = token
            os.environ["HF_TOKEN"] = token


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate public ASR datasets through the Bugsy Redis ASR worker."
    )
    parser.add_argument("--limit", type=int, default=None, help="Number of audio samples to evaluate.")
    parser.add_argument("--runtime-minutes", type=float, default=None, help="Optional ASR runtime limit.")
    parser.add_argument("--no-runtime-prompt", action="store_true", help="Skip runtime prompt in interactive mode.")
    parser.add_argument("--hf-token", default="", help="Optional Hugging Face token. Prefer HF_TOKEN env var.")
    parser.add_argument("--no-hf-token-prompt", action="store_true", help="Skip optional Hugging Face token prompt.")
    parser.add_argument("--sources", default="default", help="Comma-separated sources or 'default'.")
    parser.add_argument("--common-voice-root", default="", help="Path to a local Common Voice export.")
    parser.add_argument(
        "--enable-kaggle-common-voice",
        action="store_true",
        help="Allow downloading the large Kaggle Common Voice dataset when other Common Voice sources fail.",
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
