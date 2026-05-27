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
MAIN_SERVER_DIR = SCRIPT_DIR.parents[1]
DEFAULT_ENV_FILE = MAIN_SERVER_DIR / ".env"
DEFAULT_RESULTS_DIR = SCRIPT_DIR / "results"

sys.path.insert(0, str(MAIN_SERVER_DIR))

from app.prompts.llm_prompts_open_ai import CLEAN_PROMPT  # noqa: E402
from app.types.output_llm_type import OpenAICleanResponse  # noqa: E402


SAMPLE_QUERIES = [
    "Hey Bugsy, can I wear the HeartBug device while I am swimming or going abroad?",
    "Can I shower with HeartBug, and can I swim with it if I dry it afterwards?",
    "I am travelling overseas next week, should I keep wearing HeartBug during the trip?",
    "What should I do if the HeartBug patch starts peeling off at the edge?",
    "How do I know if the HeartBug device is still connected and recording properly?",
    "Can you remind me tomorrow morning to charge my phone before I go to the clinic?",
    "I feel a little dizzy today and my chest feels tight, what should I do?",
    "Tell me whether I can exercise with HeartBug and whether I can sleep with it on.",
    "What is the weather in Sydney today and can I wear HeartBug outside in the heat?",
    "Thanks Bugsy, that was helpful.",
    "Can I remove the device for a few minutes if it is uncomfortable?",
    "I am going for a run, then swimming, and later catching a flight interstate, can I wear it?",
    "Who won the latest Australian federal election?",
    "Can HeartBug detect a heart attack or does it only monitor my heart rhythm?",
    "I am not sure whether the sticker is stuck properly after my shower.",
    "Please stop talking for now.",
    "Can I wear HeartBug while sleeping, showering, and travelling by plane?",
    "What should I do if the app says the device is disconnected?",
    "I have a clinic appointment next Monday, remind me the day before.",
    "Can I speak to a human because I am worried about my symptoms?",
]


BUGSY_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "BugsyPipelineResponse",
        "schema": OpenAICleanResponse.model_json_schema(),
    },
}


@dataclass
class CleanRunResult:
    request_id: int
    query: str
    status: str
    latency_ms: float
    intent_count: int
    clean_count: int
    normalized_count: int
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


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = int(round((pct / 100.0) * (len(ordered) - 1)))
    return ordered[index]


def fmt_ms(value: float | None) -> str:
    return "" if value is None else f"{value:.2f}"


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


async def run_one(
    *,
    client: Any,
    model: str,
    request_id: int,
    query: str,
    timeout_s: float,
) -> CleanRunResult:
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
        parsed = OpenAICleanResponse(**json.loads(content))
        return CleanRunResult(
            request_id=request_id,
            query=query,
            status="ok",
            latency_ms=latency_ms,
            intent_count=len(parsed.classification or []),
            clean_count=len(parsed.clean_text or []),
            normalized_count=len(parsed.normalized_text or []),
            error="",
        )
    except Exception as exc:
        latency_ms = (time.perf_counter() - started) * 1000
        return CleanRunResult(
            request_id=request_id,
            query=query,
            status="error",
            latency_ms=latency_ms,
            intent_count=0,
            clean_count=0,
            normalized_count=0,
            error=f"{type(exc).__name__}: {exc}",
        )


async def run_load_test(args: argparse.Namespace) -> list[CleanRunResult]:
    try:
        from openai import AsyncOpenAI
    except ModuleNotFoundError as exc:
        raise SystemExit("Python package 'openai' is missing. Install it with: pip install openai") from exc

    env_file_values = load_env_file(args.env_file)
    api_key = args.api_key or os.getenv("OPEN_AI_KEY") or env_file_values.get("OPEN_AI_KEY")
    model = args.model or os.getenv("OPEN_AI_MODEL") or env_file_values.get("OPEN_AI_MODEL")

    if not api_key:
        raise SystemExit("OPEN_AI_KEY is missing. Set it in env, .env, or pass --api-key.")
    if not model:
        raise SystemExit("OPEN_AI_MODEL is missing. Set it in env, .env, or pass --model.")

    queries = SAMPLE_QUERIES
    total_requests = args.requests or (args.concurrent_users * args.rounds)
    semaphore = asyncio.Semaphore(args.concurrent_users)
    client = AsyncOpenAI(api_key=api_key)

    async def guarded(index: int) -> CleanRunResult:
        query = queries[index % len(queries)]
        async with semaphore:
            result = await run_one(
                client=client,
                model=model,
                request_id=index + 1,
                query=query,
                timeout_s=args.timeout_s,
            )
            print_result_line(result)
            return result

    started = time.perf_counter()
    print(
        f"Running OpenAI clean prompt load test: model={model} "
        f"concurrent_users={args.concurrent_users} requests={total_requests}"
    )
    results = await asyncio.gather(*(guarded(index) for index in range(total_requests)))
    total_s = time.perf_counter() - started
    print_summary(results, total_s)

    if args.output:
        write_csv(args.output, results, total_s)

    return results


def print_result_line(result: CleanRunResult) -> None:
    query_preview = " ".join(result.query.split())
    if len(query_preview) > 72:
        query_preview = query_preview[:69] + "..."

    if result.status == "ok":
        print(
            f"[ok] request={result.request_id} "
            f"latency_ms={result.latency_ms:.2f} "
            f"intents={result.intent_count} clean={result.clean_count} "
            f"normalized={result.normalized_count} query=\"{query_preview}\""
        )
        return

    print(
        f"[error] request={result.request_id} "
        f"latency_ms={result.latency_ms:.2f} "
        f"error={result.error} query=\"{query_preview}\""
    )


def print_summary(results: list[CleanRunResult], total_s: float) -> None:
    ok = [result for result in results if result.status == "ok"]
    errors = [result for result in results if result.status != "ok"]
    latencies = [result.latency_ms for result in ok]

    print("\n========== RESULTS ==========")
    print(f"Total wall time: {total_s:.2f}s")
    print(f"Total requests: {len(results)}")
    print(f"Successful: {len(ok)}")
    print(f"Errors: {len(errors)}")
    if total_s > 0:
        print(f"Throughput: {len(results) / total_s:.2f} requests/sec")

    if latencies:
        print("\nLatency for successful requests:")
        print(f"avg_ms: {statistics.mean(latencies):.2f}")
        print(f"p50_ms: {statistics.median(latencies):.2f}")
        print(f"p90_ms: {fmt_ms(percentile(latencies, 90))}")
        print(f"p95_ms: {fmt_ms(percentile(latencies, 95))}")
        print(f"max_ms: {max(latencies):.2f}")

    if errors:
        print("\nErrors:")
        for result in errors[:10]:
            print(f"- request={result.request_id} latency_ms={result.latency_ms:.2f} error={result.error}")


def write_csv(path: Path, results: list[CleanRunResult], total_s: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "request_id",
                "query",
                "status",
                "latency_ms",
                "intent_count",
                "clean_count",
                "normalized_count",
                "error",
                "total_wall_s",
            ],
        )
        writer.writeheader()
        for result in results:
            row: dict[str, Any] = asdict(result)
            row["latency_ms"] = f"{result.latency_ms:.2f}"
            row["total_wall_s"] = f"{total_s:.2f}"
            writer.writerow(row)
    print(f"\nWrote CSV: {path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Load test OpenAI clean/classification calls using Bugsy's CLEAN_PROMPT.",
    )
    parser.add_argument(
        "-c",
        "--concurrent-users",
        type=int,
        default=10,
        help="Number of concurrent OpenAI clean requests to keep active.",
    )
    parser.add_argument(
        "-r",
        "--rounds",
        type=int,
        default=1,
        help="Requests per concurrent user when --requests is not provided.",
    )
    parser.add_argument(
        "--requests",
        type=int,
        default=0,
        help="Total request count. Overrides --rounds * --concurrent-users.",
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
        help="Path to .env file containing OPEN_AI_KEY and OPEN_AI_MODEL.",
    )
    parser.add_argument(
        "--model",
        default="",
        help="OpenAI model override. Defaults to OPEN_AI_MODEL.",
    )
    parser.add_argument(
        "--api-key",
        default="",
        help="OpenAI API key override. Defaults to OPEN_AI_KEY.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_RESULTS_DIR / "openai_clean_load_test.csv",
        help="CSV output path.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.concurrent_users < 1:
        raise SystemExit("--concurrent-users must be >= 1")
    if args.rounds < 1:
        raise SystemExit("--rounds must be >= 1")
    if args.requests < 0:
        raise SystemExit("--requests must be >= 0")
    asyncio.run(run_load_test(args))


if __name__ == "__main__":
    main()
