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
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


SCRIPT_DIR = Path(__file__).resolve().parent
MAIN_SERVER_DIR = SCRIPT_DIR.parent
DEFAULT_ENV_FILE = MAIN_SERVER_DIR / ".env"
DEFAULT_OUTPUT = SCRIPT_DIR / "stress" / "results" / "openai_clean_model_compare.csv"

sys.path.insert(0, str(MAIN_SERVER_DIR))

from app.prompts.llm_prompts_open_ai import CLEAN_PROMPT  # noqa: E402
from app.types.output_llm_type import (  # noqa: E402
    CleanResponseValidationError,
    OpenAICleanResponse,
    validate_clean_response_payload,
)


SAMPLE_TEXTS = [
    "Check my connection now.",
    "Please adjust your device and check the leads. Check my connection again.",
    "Are my leads connected and is Bluetooth working?",
    "Remind me to reconnect the Bug in 45 minutes.",
    "Can you remind me in 1 hour?",
    "I feel dizzy and my chest feels tight.",
    "Can I shower with HeartBug and travel overseas with it?",
    "Thanks Bugsy, that was helpful.",
    "Who won the latest Australian federal election?",
    "Can I speak to a human because I am worried about my symptoms?",
]

DEFAULT_MODELS = ["gpt-4.1-mini", "gpt-4.1-nano"]

BUGSY_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "BugsyPipelineResponse",
        "strict": True,
        "schema": OpenAICleanResponse.model_json_schema(),
    },
}


@dataclass
class CompareResult:
    model: str
    round_id: int
    status: str
    latency_ms: float
    repaired_count: int
    query: str
    clean_text: str
    normalized_text: str
    classification: str
    needs_web_search: str
    remind_period: str
    is_small_talk: str
    small_talk_response: str
    calming_response: str
    error: str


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


def json_compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def build_messages(query: str) -> list[dict[str, str]]:
    current_datetime_msg = {
        "role": "system",
        "content": (
            "Current datetime (Australia/Sydney): "
            f"{datetime.now(ZoneInfo('Australia/Sydney'))}. "
            "Treat this as factual ground truth."
        ),
    }
    return [
        {"role": "system", "content": CLEAN_PROMPT},
        current_datetime_msg,
        {"role": "user", "content": query},
    ]


async def classify_once(
    *,
    client: Any,
    model: str,
    round_id: int,
    query: str,
    timeout_s: float,
) -> CompareResult:
    started = time.perf_counter()
    try:
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model=model,
                response_format=BUGSY_RESPONSE_FORMAT,
                messages=build_messages(query),
            ),
            timeout=timeout_s,
        )
        latency_ms = (time.perf_counter() - started) * 1000
        content = response.choices[0].message.content or "{}"
        payload = json.loads(content)
        parsed, repaired_count = validate_clean_response_payload(payload)

        return CompareResult(
            model=model,
            round_id=round_id,
            status="ok",
            latency_ms=latency_ms,
            repaired_count=repaired_count,
            query=query,
            clean_text=json_compact(parsed.clean_text),
            normalized_text=json_compact(parsed.normalized_text),
            classification=json_compact([item.model_dump() for item in parsed.classification]),
            needs_web_search=str(parsed.needs_web_search),
            remind_period="" if parsed.remindPeriod is None else parsed.remindPeriod,
            is_small_talk=str(parsed.is_small_talk),
            small_talk_response=parsed.small_talk_response,
            calming_response=parsed.calming_response,
            error="",
        )
    except (CleanResponseValidationError, json.JSONDecodeError) as exc:
        latency_ms = (time.perf_counter() - started) * 1000
        return CompareResult(
            model=model,
            round_id=round_id,
            status="validation_error",
            latency_ms=latency_ms,
            repaired_count=0,
            query=query,
            clean_text="",
            normalized_text="",
            classification="",
            needs_web_search="",
            remind_period="",
            is_small_talk="",
            small_talk_response="",
            calming_response="",
            error=f"{type(exc).__name__}: {exc}",
        )
    except Exception as exc:
        latency_ms = (time.perf_counter() - started) * 1000
        return CompareResult(
            model=model,
            round_id=round_id,
            status="error",
            latency_ms=latency_ms,
            repaired_count=0,
            query=query,
            clean_text="",
            normalized_text="",
            classification="",
            needs_web_search="",
            remind_period="",
            is_small_talk="",
            small_talk_response="",
            calming_response="",
            error=f"{type(exc).__name__}: {exc}",
        )


def print_result(result: CompareResult) -> None:
    query_preview = " ".join(result.query.split())
    if len(query_preview) > 70:
        query_preview = query_preview[:67] + "..."

    print(
        f"[{result.status}] model={result.model} round={result.round_id} "
        f"latency_ms={result.latency_ms:.2f} repairs={result.repaired_count} "
        f"query=\"{query_preview}\""
    )
    if result.status == "ok":
        print(f"  normalized={result.normalized_text}")
        print(f"  classification={result.classification}")
        print(f"  web={result.needs_web_search} reminder={result.remind_period or 'null'}")
        return

    print(f"  error={result.error}")


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = int(round((pct / 100.0) * (len(ordered) - 1)))
    return ordered[index]


def print_summary(results: list[CompareResult]) -> None:
    print("\n========== SUMMARY ==========")
    for model in sorted({result.model for result in results}):
        model_results = [result for result in results if result.model == model]
        ok = [result for result in model_results if result.status == "ok"]
        latencies = [result.latency_ms for result in ok]
        repairs = sum(result.repaired_count for result in ok)
        print(f"\n{model}")
        print(f"  total={len(model_results)} ok={len(ok)} errors={len(model_results) - len(ok)} repairs={repairs}")
        if latencies:
            print(f"  avg_ms={statistics.mean(latencies):.2f}")
            print(f"  p50_ms={statistics.median(latencies):.2f}")
            print(f"  p95_ms={percentile(latencies, 95):.2f}")
            print(f"  max_ms={max(latencies):.2f}")


def write_csv(path: Path, results: list[CompareResult]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(asdict(results[0]).keys()))
        writer.writeheader()
        for result in results:
            row = asdict(result)
            row["latency_ms"] = f"{result.latency_ms:.2f}"
            writer.writerow(row)
    print(f"\nWrote CSV: {path}")


async def run_compare(args: argparse.Namespace) -> list[CompareResult]:
    try:
        from openai import AsyncOpenAI
    except ModuleNotFoundError as exc:
        raise SystemExit("Python package 'openai' is missing. Install it with: pip install openai") from exc

    env_values = load_env_file(args.env_file)
    api_key = args.api_key or os.getenv("OPEN_AI_KEY") or env_values.get("OPEN_AI_KEY")
    if not api_key:
        raise SystemExit("OPEN_AI_KEY is missing. Set it in env, .env, or pass --api-key.")

    models = [model.strip() for model in args.models.split(",") if model.strip()]
    if not models:
        raise SystemExit("--models must contain at least one model")

    sample_texts = SAMPLE_TEXTS[:args.rounds]
    if args.rounds > len(SAMPLE_TEXTS):
        for index in range(args.rounds - len(SAMPLE_TEXTS)):
            sample_texts.append(SAMPLE_TEXTS[index % len(SAMPLE_TEXTS)])

    client = AsyncOpenAI(api_key=api_key)
    results: list[CompareResult] = []

    print(
        "Running clean/classification model comparison: "
        f"models={','.join(models)} rounds_per_model={len(sample_texts)}"
    )
    for model in models:
        for index, query in enumerate(sample_texts, start=1):
            result = await classify_once(
                client=client,
                model=model,
                round_id=index,
                query=query,
                timeout_s=args.timeout_s,
            )
            results.append(result)
            print_result(result)

    print_summary(results)
    if not args.no_output:
        write_csv(args.output, results)
    return results


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Compare GPT-4.1 mini and nano on Bugsy clean/classification output "
            "using the current CLEAN_PROMPT and strict schema."
        ),
    )
    parser.add_argument(
        "--models",
        default=",".join(DEFAULT_MODELS),
        help="Comma-separated model names to compare.",
    )
    parser.add_argument(
        "--rounds",
        type=int,
        default=10,
        help="Number of sample classifications per model.",
    )
    parser.add_argument(
        "--timeout-s",
        type=float,
        default=60.0,
        help="Per-request timeout in seconds.",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=DEFAULT_ENV_FILE,
        help="Path to .env containing OPEN_AI_KEY.",
    )
    parser.add_argument(
        "--api-key",
        default="",
        help="OpenAI API key override. Defaults to OPEN_AI_KEY.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="CSV output path.",
    )
    parser.add_argument(
        "--no-output",
        action="store_true",
        help="Print results without writing a CSV file.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.rounds < 1:
        raise SystemExit("--rounds must be >= 1")
    if args.timeout_s <= 0:
        raise SystemExit("--timeout-s must be > 0")
    asyncio.run(run_compare(args))


if __name__ == "__main__":
    main()
