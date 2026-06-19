#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import statistics
import sys
import time
import zipfile
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
MAIN_SERVER_DIR = SCRIPT_DIR.parents[2]
DEFAULT_ENV_FILE = MAIN_SERVER_DIR / ".env"
DEFAULT_INPUT_CSV = SCRIPT_DIR / "intent_test_set.csv"
DEFAULT_RESULTS_DIR = SCRIPT_DIR / "results"

if str(MAIN_SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(MAIN_SERVER_DIR))

SAMPLE_FIELDS = [
    "run_id",
    "sample_id",
    "text",
    "expected_paths",
    "predicted_paths",
    "expected_primary_path",
    "predicted_primary_path",
    "clean_text",
    "normalized_text",
    "confidence",
    "is_small_talk",
    "needs_web_search",
    "remind_period",
    "primary_exact_match",
    "path_set_match",
    "intent_match",
    "category_match",
    "subcategory_match",
    "latency_ms",
    "status",
    "error",
    "tags",
]

SUMMARY_FIELDS = [
    "group_type",
    "group_name",
    "count",
    "ok",
    "failed",
    "primary_exact_accuracy",
    "path_set_accuracy",
    "intent_accuracy",
    "category_accuracy",
    "subcategory_accuracy",
    "failure_rate",
    "latency_p50_ms",
    "latency_p95_ms",
    "latency_max_ms",
]

CONFUSION_FIELDS = [
    "expected_primary_path",
    "predicted_primary_path",
    "count",
]


@dataclass(frozen=True)
class IntentPath:
    intent: str
    category: str
    subcategory: str = ""

    @classmethod
    def parse(cls, value: str) -> "IntentPath":
        parts = [part.strip() for part in (value or "").split("|")]
        if len(parts) != 3:
            raise ValueError(f"Expected intent path format intent|category|subcategory, got {value!r}")
        return cls(parts[0], parts[1], parts[2])

    def as_string(self) -> str:
        return f"{self.intent}|{self.category}|{self.subcategory}"


@dataclass
class IntentSample:
    row_number: int
    sample_id: str
    text: str
    expected_paths: list[IntentPath]
    tags: str


@dataclass
class EvalResult:
    run_id: str
    sample_id: str
    text: str
    expected_paths: str
    predicted_paths: str
    expected_primary_path: str
    predicted_primary_path: str
    clean_text: str
    normalized_text: str
    confidence: str
    is_small_talk: str
    needs_web_search: str
    remind_period: str
    primary_exact_match: str
    path_set_match: str
    intent_match: str
    category_match: str
    subcategory_match: str
    latency_ms: str
    status: str
    error: str
    tags: str


def load_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}

    values: dict[str, str] = {}
    for raw_line in path.read_text("utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def apply_env_defaults(values: dict[str, str]) -> None:
    for key, value in values.items():
        os.environ.setdefault(key, value)


def now_run_id() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def fmt_bool(value: bool | None) -> str:
    if value is None:
        return ""
    return "true" if value else "false"


def fmt_float(value: float | None, digits: int = 4) -> str:
    if value is None:
        return ""
    return f"{value:.{digits}f}"


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (pct / 100.0)
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    weight = rank - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def split_expected_paths(row: dict[str, str], row_number: int) -> list[IntentPath]:
    expected_paths = (row.get("expected_paths") or "").strip()
    if expected_paths:
        return [
            IntentPath.parse(part)
            for part in expected_paths.split(";")
            if part.strip()
        ]

    intent = (row.get("expected_intent") or "").strip()
    category = (row.get("expected_category") or "").strip()
    subcategory = (row.get("expected_subcategory") or "").strip()
    if not intent or not category:
        raise ValueError(
            f"row {row_number}: expected_paths or expected_intent/expected_category is required"
        )
    return [IntentPath(intent, category, subcategory)]


def path_list_to_string(paths: list[IntentPath]) -> str:
    return ";".join(path.as_string() for path in paths)


def validate_intent_paths(paths: list[IntentPath], row_number: int, sample_id: str) -> None:
    from app.types.output_llm_type import INTENT_CATEGORIES, allowed_subcategories

    for path in paths:
        if path.intent not in INTENT_CATEGORIES:
            raise ValueError(
                f"row {row_number} sample_id={sample_id}: invalid intent {path.intent!r}"
            )
        if path.category not in INTENT_CATEGORIES[path.intent]:
            raise ValueError(
                f"row {row_number} sample_id={sample_id}: category {path.category!r} "
                f"is not valid for intent {path.intent!r}"
            )
        allowed_subs = allowed_subcategories(path.intent, path.category)
        if path.subcategory not in allowed_subs:
            raise ValueError(
                f"row {row_number} sample_id={sample_id}: subcategory {path.subcategory!r} "
                f"is not valid for {path.intent}|{path.category}; allowed={sorted(allowed_subs)!r}"
            )


def row_error_result(run_id: str, row_number: int, row: dict[str, str], error: str) -> EvalResult:
    sample_id = (row.get("sample_id") or f"row_{row_number}").strip()
    text = (row.get("text") or "").strip()
    tags = (row.get("tags") or "").strip()
    return EvalResult(
        run_id=run_id,
        sample_id=sample_id,
        text=text,
        expected_paths="",
        predicted_paths="",
        expected_primary_path="",
        predicted_primary_path="",
        clean_text="",
        normalized_text="",
        confidence="",
        is_small_talk="",
        needs_web_search="",
        remind_period="",
        primary_exact_match="",
        path_set_match="",
        intent_match="",
        category_match="",
        subcategory_match="",
        latency_ms="",
        status="row_error",
        error=error,
        tags=tags,
    )


def load_samples(path: Path, run_id: str) -> tuple[list[IntentSample], list[EvalResult]]:
    if not path.exists():
        raise SystemExit(f"Input CSV not found: {path}")

    samples: list[IntentSample] = []
    row_errors: list[EvalResult] = []
    validation_errors: list[str] = []

    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        required = {"sample_id", "text", "expected_intent", "expected_category", "expected_subcategory", "expected_paths", "tags"}
        missing = required.difference(reader.fieldnames or [])
        if missing:
            raise SystemExit(f"Input CSV missing required columns: {', '.join(sorted(missing))}")

        for row_number, row in enumerate(reader, start=2):
            sample_id = (row.get("sample_id") or "").strip()
            text = (row.get("text") or "").strip()
            tags = (row.get("tags") or "").strip()

            if not sample_id:
                row_errors.append(row_error_result(run_id, row_number, row, "sample_id is empty"))
                continue
            if not text:
                row_errors.append(row_error_result(run_id, row_number, row, "text is empty"))
                continue

            try:
                expected_paths = split_expected_paths(row, row_number)
                if not expected_paths:
                    raise ValueError(f"row {row_number}: no expected paths parsed")
                validate_intent_paths(expected_paths, row_number, sample_id)
            except ValueError as exc:
                validation_errors.append(str(exc))
                continue

            samples.append(
                IntentSample(
                    row_number=row_number,
                    sample_id=sample_id,
                    text=text,
                    expected_paths=expected_paths,
                    tags=tags,
                )
            )

    if validation_errors:
        preview = "\n".join(f"- {err}" for err in validation_errors[:20])
        extra = "" if len(validation_errors) <= 20 else f"\n... and {len(validation_errors) - 20} more"
        raise SystemExit(f"Invalid expected intent labels in CSV:\n{preview}{extra}")

    return samples, row_errors


def predicted_paths_from_response(response: Any) -> list[IntentPath]:
    paths: list[IntentPath] = []
    for item in response.classification or []:
        paths.append(IntentPath(item.intent, item.category, item.subcategory or ""))
    return paths


def compare_paths(expected: list[IntentPath], predicted: list[IntentPath]) -> dict[str, bool]:
    expected_primary = expected[0] if expected else None
    predicted_primary = predicted[0] if predicted else None
    return {
        "primary_exact_match": expected_primary == predicted_primary,
        "path_set_match": {p.as_string() for p in expected} == {p.as_string() for p in predicted},
        "intent_match": bool(expected_primary and predicted_primary and expected_primary.intent == predicted_primary.intent),
        "category_match": bool(expected_primary and predicted_primary and expected_primary.category == predicted_primary.category),
        "subcategory_match": bool(expected_primary and predicted_primary and expected_primary.subcategory == predicted_primary.subcategory),
    }


async def evaluate_one(sample: IntentSample, run_id: str, llm: Any, timeout_s: float) -> EvalResult:
    started = time.perf_counter()
    expected_primary = sample.expected_paths[0].as_string()
    try:
        clean_result = await asyncio.wait_for(
            llm.clean_transcription(raw_text=sample.text, chat_history=[]),
            timeout=timeout_s,
        )
        latency_ms = (time.perf_counter() - started) * 1000

        if clean_result.response is None:
            return EvalResult(
                run_id=run_id,
                sample_id=sample.sample_id,
                text=sample.text,
                expected_paths=path_list_to_string(sample.expected_paths),
                predicted_paths="",
                expected_primary_path=expected_primary,
                predicted_primary_path="",
                clean_text="",
                normalized_text="",
                confidence="",
                is_small_talk="",
                needs_web_search="",
                remind_period="",
                primary_exact_match="false",
                path_set_match="false",
                intent_match="false",
                category_match="false",
                subcategory_match="false",
                latency_ms=fmt_float(latency_ms, 2),
                status="error",
                error="clean_transcription returned no validated response",
                tags=sample.tags,
            )

        response = clean_result.response
        predicted_paths = predicted_paths_from_response(response)
        predicted_primary = predicted_paths[0].as_string() if predicted_paths else ""
        confidence = response.classification[0].confidence if response.classification else None
        matches = compare_paths(sample.expected_paths, predicted_paths)

        return EvalResult(
            run_id=run_id,
            sample_id=sample.sample_id,
            text=sample.text,
            expected_paths=path_list_to_string(sample.expected_paths),
            predicted_paths=path_list_to_string(predicted_paths),
            expected_primary_path=expected_primary,
            predicted_primary_path=predicted_primary,
            clean_text=" | ".join(response.clean_text or []),
            normalized_text=" | ".join(response.normalized_text or []),
            confidence=fmt_float(confidence),
            is_small_talk=fmt_bool(response.is_small_talk),
            needs_web_search=fmt_bool(response.needs_web_search),
            remind_period=response.remindPeriod or "",
            primary_exact_match=fmt_bool(matches["primary_exact_match"]),
            path_set_match=fmt_bool(matches["path_set_match"]),
            intent_match=fmt_bool(matches["intent_match"]),
            category_match=fmt_bool(matches["category_match"]),
            subcategory_match=fmt_bool(matches["subcategory_match"]),
            latency_ms=fmt_float(latency_ms, 2),
            status="ok",
            error="",
            tags=sample.tags,
        )
    except Exception as exc:
        latency_ms = (time.perf_counter() - started) * 1000
        return EvalResult(
            run_id=run_id,
            sample_id=sample.sample_id,
            text=sample.text,
            expected_paths=path_list_to_string(sample.expected_paths),
            predicted_paths="",
            expected_primary_path=expected_primary,
            predicted_primary_path="",
            clean_text="",
            normalized_text="",
            confidence="",
            is_small_talk="",
            needs_web_search="",
            remind_period="",
            primary_exact_match="false",
            path_set_match="false",
            intent_match="false",
            category_match="false",
            subcategory_match="false",
            latency_ms=fmt_float(latency_ms, 2),
            status="error",
            error=f"{type(exc).__name__}: {exc}",
            tags=sample.tags,
        )


def is_true(value: str) -> bool:
    return value == "true"


def summarize_group(results: list[EvalResult], group_type: str, group_name: str) -> dict[str, str]:
    count = len(results)
    ok = [result for result in results if result.status == "ok"]
    failed = count - len(ok)
    latencies = [
        float(result.latency_ms)
        for result in ok
        if result.latency_ms
    ]

    def acc(field: str) -> str:
        if not ok:
            return ""
        return fmt_float(
            sum(1 for result in ok if is_true(getattr(result, field))) / len(ok),
            4,
        )

    return {
        "group_type": group_type,
        "group_name": group_name,
        "count": str(count),
        "ok": str(len(ok)),
        "failed": str(failed),
        "primary_exact_accuracy": acc("primary_exact_match"),
        "path_set_accuracy": acc("path_set_match"),
        "intent_accuracy": acc("intent_match"),
        "category_accuracy": acc("category_match"),
        "subcategory_accuracy": acc("subcategory_match"),
        "failure_rate": fmt_float(failed / count if count else 0.0, 4),
        "latency_p50_ms": fmt_float(statistics.median(latencies), 2) if latencies else "",
        "latency_p95_ms": fmt_float(percentile(latencies, 95), 2),
        "latency_max_ms": fmt_float(max(latencies), 2) if latencies else "",
    }


def build_summary_rows(results: list[EvalResult]) -> list[dict[str, str]]:
    rows = [summarize_group(results, "overall", "all")]

    by_expected: dict[str, list[EvalResult]] = defaultdict(list)
    by_tag: dict[str, list[EvalResult]] = defaultdict(list)

    for result in results:
        expected = result.expected_primary_path or "row_error"
        by_expected[expected].append(result)
        for tag in [part.strip() for part in result.tags.split(";") if part.strip()]:
            by_tag[tag].append(result)

    for name in sorted(by_expected):
        rows.append(summarize_group(by_expected[name], "expected_primary_path", name))
    for name in sorted(by_tag):
        rows.append(summarize_group(by_tag[name], "tag", name))

    return rows


def build_confusion_rows(results: list[EvalResult]) -> list[dict[str, str]]:
    counts = Counter(
        (result.expected_primary_path or "row_error", result.predicted_primary_path or "none")
        for result in results
    )
    return [
        {
            "expected_primary_path": expected,
            "predicted_primary_path": predicted,
            "count": str(count),
        }
        for (expected, predicted), count in sorted(counts.items())
    ]


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_report(
    path: Path,
    *,
    run_id: str,
    config: dict[str, Any],
    summary_rows: list[dict[str, str]],
    results: list[EvalResult],
    zip_name: str,
) -> None:
    overall = summary_rows[0]
    failures = [result for result in results if result.status != "ok" or result.primary_exact_match != "true"]
    failures = failures[:25]

    lines = [
        f"# Intent Recognition Evaluation Report",
        "",
        f"| Field | Value |",
        f"| --- | --- |",
        f"| Run ID | `{run_id}` |",
        f"| Model | `{config['model']}` |",
        f"| Input CSV | `{config['input_csv']}` |",
        f"| Samples | {overall['count']} |",
        f"| Successful Calls | {overall['ok']} |",
        f"| Failed Calls | {overall['failed']} |",
        f"| Primary Exact Accuracy | {overall['primary_exact_accuracy']} |",
        f"| Path Set Accuracy | {overall['path_set_accuracy']} |",
        f"| Intent Accuracy | {overall['intent_accuracy']} |",
        f"| Category Accuracy | {overall['category_accuracy']} |",
        f"| Subcategory Accuracy | {overall['subcategory_accuracy']} |",
        f"| Failure Rate | {overall['failure_rate']} |",
        f"| P50 Latency | {overall['latency_p50_ms']} ms |",
        f"| P95 Latency | {overall['latency_p95_ms']} ms |",
        f"| Max Latency | {overall['latency_max_ms']} ms |",
        f"| Zip Bundle | `{zip_name}` |",
        "",
        "## Acceptance",
        "",
        "| Metric | Target | Result | Status |",
        "| --- | ---: | ---: | --- |",
    ]

    primary_accuracy = float(overall["primary_exact_accuracy"] or 0.0)
    failure_rate = float(overall["failure_rate"] or 1.0)
    lines.append(f"| Primary exact path accuracy | >= 0.9500 | {primary_accuracy:.4f} | {'PASS' if primary_accuracy >= 0.95 else 'FAIL'} |")
    lines.append(f"| Stretch accuracy | >= 0.9800 | {primary_accuracy:.4f} | {'PASS' if primary_accuracy >= 0.98 else 'FAIL'} |")
    lines.append(f"| Failure rate | < 0.0100 | {failure_rate:.4f} | {'PASS' if failure_rate < 0.01 else 'FAIL'} |")

    lines.extend([
        "",
        "## Confluence Summary",
        "",
        "| Area | Value |",
        "| --- | ---: |",
        f"| Overall primary exact accuracy | {overall['primary_exact_accuracy']} |",
        f"| Overall path-set accuracy | {overall['path_set_accuracy']} |",
        f"| Failed classification rate | {overall['failure_rate']} |",
        f"| P95 classification latency | {overall['latency_p95_ms']} ms |",
        "",
        "## Accuracy By Expected Primary Path",
        "",
        "| Expected Primary Path | Count | Primary Accuracy | Path Set Accuracy | Failures |",
        "| --- | ---: | ---: | ---: | ---: |",
    ])

    for row in summary_rows[1:]:
        if row["group_type"] != "expected_primary_path":
            continue
        lines.append(
            f"| `{row['group_name']}` | {row['count']} | {row['primary_exact_accuracy']} | "
            f"{row['path_set_accuracy']} | {row['failed']} |"
        )

    lines.extend([
        "",
        "## Worst / Failed Samples",
        "",
        "| Sample ID | Expected | Predicted | Status | Error | Text |",
        "| --- | --- | --- | --- | --- | --- |",
    ])

    for result in failures:
        text = result.text.replace("|", "\\|")[:160]
        error = result.error.replace("|", "\\|")[:120]
        lines.append(
            f"| `{result.sample_id}` | `{result.expected_primary_path}` | "
            f"`{result.predicted_primary_path or 'none'}` | {result.status} | {error} | {text} |"
        )

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def create_zip(zip_path: Path, files: list[Path]) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in files:
            zf.write(file_path, arcname=file_path.name)


def print_progress(completed: int, total: int, results: list[EvalResult], started: float) -> None:
    ok = [result for result in results if result.status == "ok"]
    failed = completed - len(ok)
    primary = (
        sum(1 for result in ok if result.primary_exact_match == "true") / len(ok)
        if ok
        else 0.0
    )
    latencies = [float(result.latency_ms) for result in ok if result.latency_ms]
    p50 = statistics.median(latencies) if latencies else 0.0
    elapsed = time.perf_counter() - started
    eta = (elapsed / completed) * (total - completed) if completed else 0.0
    print(
        f"\rcompleted={completed}/{total} failed={failed} "
        f"primary_acc={primary:.3f} p50_ms={p50:.0f} elapsed_s={elapsed:.1f} eta_s={eta:.1f}",
        end="",
        flush=True,
    )


async def run_eval(args: argparse.Namespace) -> list[EvalResult]:
    run_id = args.run_id or now_run_id()

    sys.path.insert(0, str(MAIN_SERVER_DIR))
    apply_env_defaults(load_env_file(args.env_file))

    api_key = os.getenv("OPEN_AI_KEY", "").strip()
    model = os.getenv("OPEN_AI_MODEL", "").strip()
    if not api_key or api_key == "change-me":
        raise SystemExit("OPEN_AI_KEY is missing. Set it in env or main_server/.env.")
    if not model or model == "change-me":
        raise SystemExit("OPEN_AI_MODEL is missing. Set it in env or main_server/.env.")

    try:
        from openai import AsyncOpenAI
        from app.services.llm_service_open_ai import LLMService
    except ModuleNotFoundError as exc:
        raise SystemExit(
            "Missing Python dependency. Install with: "
            "python -m pip install -r main_server/tests/evaluation/intent_recognition/requirements-eval.txt"
        ) from exc

    samples, row_errors = load_samples(args.input_csv, run_id)
    if args.limit is not None:
        samples = samples[: args.limit]

    if not samples and not row_errors:
        raise SystemExit("No samples found in input CSV.")

    llm = LLMService(model=model, client=AsyncOpenAI(api_key=api_key), timeout=args.timeout_s)
    semaphore = asyncio.Semaphore(args.concurrency)

    async def guarded(sample: IntentSample) -> EvalResult:
        async with semaphore:
            return await evaluate_one(sample, run_id, llm, args.timeout_s)

    print(
        f"Running intent recognition evaluation: samples={len(samples)} "
        f"row_errors={len(row_errors)} model={model} concurrency={args.concurrency}"
    )

    started = time.perf_counter()
    results: list[EvalResult] = list(row_errors)
    tasks = [asyncio.create_task(guarded(sample)) for sample in samples]
    completed = len(row_errors)
    total = len(row_errors) + len(tasks)

    for task in asyncio.as_completed(tasks):
        results.append(await task)
        completed += 1
        print_progress(completed, total, results, started)
    print()

    results.sort(key=lambda result: result.sample_id)

    results_dir = args.results_dir
    results_dir.mkdir(parents=True, exist_ok=True)

    config_payload = {
        "run_id": run_id,
        "model": model,
        "open_ai_key_provided": bool(api_key),
        "input_csv": str(args.input_csv),
        "limit": args.limit,
        "concurrency": args.concurrency,
        "timeout_s": args.timeout_s,
        "total_results": len(results),
        "evaluated_samples": len(samples),
        "row_errors": len(row_errors),
    }

    config_path = results_dir / f"intent_eval_{run_id}_config.json"
    samples_path = results_dir / f"intent_eval_{run_id}_samples.csv"
    summary_path = results_dir / f"intent_eval_{run_id}_summary.csv"
    confusion_path = results_dir / f"intent_eval_{run_id}_confusion_matrix.csv"
    report_path = results_dir / f"intent_eval_{run_id}_report.md"
    zip_path = results_dir / f"intent_eval_{run_id}.zip"

    summary_rows = build_summary_rows(results)
    confusion_rows = build_confusion_rows(results)

    write_json(config_path, config_payload)
    write_csv(samples_path, SAMPLE_FIELDS, [asdict(result) for result in results])
    write_csv(summary_path, SUMMARY_FIELDS, summary_rows)
    write_csv(confusion_path, CONFUSION_FIELDS, confusion_rows)
    write_report(
        report_path,
        run_id=run_id,
        config=config_payload,
        summary_rows=summary_rows,
        results=results,
        zip_name=zip_path.name,
    )
    create_zip(zip_path, [config_path, samples_path, summary_path, confusion_path, report_path])

    print(f"Wrote report: {report_path}")
    print(f"Wrote zip: {zip_path}")
    return results


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate Bugsy intent recognition using the real OpenAI clean/classification path.",
    )
    parser.add_argument(
        "--input-csv",
        type=Path,
        default=DEFAULT_INPUT_CSV,
        help="Golden intent dataset CSV.",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=DEFAULT_ENV_FILE,
        help="Path to .env containing OPEN_AI_KEY and OPEN_AI_MODEL.",
    )
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=DEFAULT_RESULTS_DIR,
        help="Directory for evaluation outputs.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of valid samples to evaluate. Defaults to all rows.",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=5,
        help="Concurrent OpenAI clean/classification calls.",
    )
    parser.add_argument(
        "--timeout-s",
        type=float,
        default=60.0,
        help="Per-sample timeout in seconds.",
    )
    parser.add_argument(
        "--run-id",
        default="",
        help="Optional run id. Defaults to timestamp.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.limit is not None and args.limit < 1:
        raise SystemExit("--limit must be >= 1")
    if args.concurrency < 1:
        raise SystemExit("--concurrency must be >= 1")
    if args.timeout_s <= 0:
        raise SystemExit("--timeout-s must be > 0")
    asyncio.run(run_eval(args))


if __name__ == "__main__":
    main()
