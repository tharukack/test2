#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import csv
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

from app.prompts.llm_prompts_open_ai import RESPONSE_PROMPT  # noqa: E402


SAMPLE_QUERIES = [
    "Can I wear HeartBug while swimming?",
    "Can I wear HeartBug when I go overseas?",
    "What should I do if the patch starts peeling off?",
    "Can I shower while wearing HeartBug?",
    "What happens if the device disconnects from my phone?",
    "Can I wear HeartBug while sleeping?",
    "Can I exercise while wearing the HeartBug device?",
    "What should I do if my skin is irritated under the sticker?",
    "Can I fly interstate while wearing HeartBug?",
    "How do I know if HeartBug is still recording?",
]

HARDCODED_KB_CONTEXT = [
    (
        "You can wear HeartBug in the shower, but it is best to take it off before "
        "swimming or any water sports. It is not made to handle being underwater "
        "for a swim. Put it back on once you are dry."
    ),
    (
        "HeartBug is designed for use in Australia and is covered under Medicare, "
        "so it is not meant to be taken overseas. If you are planning to travel "
        "abroad, let your doctor or clinic know. Travelling within Australia by "
        "flight or train is okay."
    ),
    (
        "If the HeartBug patch starts peeling off, press the edges back down if "
        "it is still comfortable. If it will not stay attached or your skin is "
        "irritated, contact the clinic."
    ),
    (
        "If the app says the device is disconnected, check that Bluetooth is on, "
        "keep your phone nearby, and follow the app instructions to reconnect."
    ),
    (
        "If irritation is clearly from the HeartBug sticker or adhesive, a mild "
        "1% hydrocortisone spray such as DermAid 1% can sometimes help minor skin "
        "irritation. If the irritation is severe or does not settle, contact the clinic."
    ),
    (
        "HeartBug is intended to keep recording while you sleep and during normal "
        "daily activities. Keep your phone nearby when possible."
    ),
]


@dataclass
class StreamRunResult:
    request_id: int
    query: str
    status: str
    first_token_ms: float | None
    total_ms: float
    output_chars: int
    output_tokens: int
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
    prompt = RESPONSE_PROMPT.format(context="\n".join(HARDCODED_KB_CONTEXT))
    return [
        {"role": "system", "content": prompt},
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
    temperature: float,
) -> StreamRunResult:
    started = time.perf_counter()
    first_token_ms: float | None = None
    output_parts: list[str] = []
    output_tokens = 0

    try:
        stream = await asyncio.wait_for(
            client.chat.completions.create(
                model=model,
                temperature=temperature,
                messages=build_messages(query),
                stream=True,
            ),
            timeout=timeout_s,
        )

        async with asyncio.timeout(timeout_s):
            async for event in stream:
                delta = event.choices[0].delta
                if not delta or not delta.content:
                    continue
                if first_token_ms is None:
                    first_token_ms = (time.perf_counter() - started) * 1000
                output_parts.append(delta.content)
                output_tokens += 1

        total_ms = (time.perf_counter() - started) * 1000
        output = "".join(output_parts)
        return StreamRunResult(
            request_id=request_id,
            query=query,
            status="ok",
            first_token_ms=first_token_ms,
            total_ms=total_ms,
            output_chars=len(output),
            output_tokens=output_tokens,
            error="",
        )
    except Exception as exc:
        total_ms = (time.perf_counter() - started) * 1000
        return StreamRunResult(
            request_id=request_id,
            query=query,
            status="error",
            first_token_ms=first_token_ms,
            total_ms=total_ms,
            output_chars=sum(len(part) for part in output_parts),
            output_tokens=output_tokens,
            error=f"{type(exc).__name__}: {exc}",
        )


async def run_load_test(args: argparse.Namespace) -> list[StreamRunResult]:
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

    total_requests = args.requests or (args.concurrent_users * args.rounds)
    semaphore = asyncio.Semaphore(args.concurrent_users)
    client = AsyncOpenAI(api_key=api_key)

    async def guarded(index: int) -> StreamRunResult:
        query = SAMPLE_QUERIES[index % len(SAMPLE_QUERIES)]
        async with semaphore:
            result = await run_one(
                client=client,
                model=model,
                request_id=index + 1,
                query=query,
                timeout_s=args.timeout_s,
                temperature=args.temperature,
            )
            print_result_line(result)
            return result

    started = time.perf_counter()
    print(
        f"Running OpenAI streaming response load test: model={model} "
        f"concurrent_users={args.concurrent_users} requests={total_requests}"
    )
    results = await asyncio.gather(*(guarded(index) for index in range(total_requests)))
    total_s = time.perf_counter() - started
    print_summary(results, total_s)

    if args.output:
        write_csv(args.output, results, total_s)

    return results


def print_result_line(result: StreamRunResult) -> None:
    query_preview = " ".join(result.query.split())
    if len(query_preview) > 72:
        query_preview = query_preview[:69] + "..."

    if result.status == "ok":
        print(
            f"[ok] request={result.request_id} "
            f"first_token_ms={fmt_ms(result.first_token_ms)} "
            f"total_ms={result.total_ms:.2f} "
            f"chunks={result.output_tokens} chars={result.output_chars} "
            f"query=\"{query_preview}\""
        )
        return

    print(
        f"[error] request={result.request_id} "
        f"first_token_ms={fmt_ms(result.first_token_ms)} "
        f"total_ms={result.total_ms:.2f} "
        f"error={result.error} query=\"{query_preview}\""
    )


def print_summary(results: list[StreamRunResult], total_s: float) -> None:
    ok = [result for result in results if result.status == "ok"]
    errors = [result for result in results if result.status != "ok"]
    first_token = [result.first_token_ms for result in ok if result.first_token_ms is not None]
    total_latencies = [result.total_ms for result in ok]

    print("\n========== RESULTS ==========")
    print(f"Total wall time: {total_s:.2f}s")
    print(f"Total requests: {len(results)}")
    print(f"Successful: {len(ok)}")
    print(f"Errors: {len(errors)}")
    if total_s > 0:
        print(f"Throughput: {len(results) / total_s:.2f} requests/sec")

    if first_token:
        print("\nFirst token latency:")
        print(f"avg_ms: {statistics.mean(first_token):.2f}")
        print(f"p50_ms: {statistics.median(first_token):.2f}")
        print(f"p90_ms: {fmt_ms(percentile(first_token, 90))}")
        print(f"p95_ms: {fmt_ms(percentile(first_token, 95))}")
        print(f"max_ms: {max(first_token):.2f}")

    if total_latencies:
        print("\nFull stream latency:")
        print(f"avg_ms: {statistics.mean(total_latencies):.2f}")
        print(f"p50_ms: {statistics.median(total_latencies):.2f}")
        print(f"p90_ms: {fmt_ms(percentile(total_latencies, 90))}")
        print(f"p95_ms: {fmt_ms(percentile(total_latencies, 95))}")
        print(f"max_ms: {max(total_latencies):.2f}")

    if errors:
        print("\nErrors:")
        for result in errors[:10]:
            print(f"- request={result.request_id} total_ms={result.total_ms:.2f} error={result.error}")


def write_csv(path: Path, results: list[StreamRunResult], total_s: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "request_id",
                "query",
                "status",
                "first_token_ms",
                "total_ms",
                "output_chars",
                "output_tokens",
                "error",
                "total_wall_s",
            ],
        )
        writer.writeheader()
        for result in results:
            row = asdict(result)
            row["first_token_ms"] = fmt_ms(result.first_token_ms)
            row["total_ms"] = f"{result.total_ms:.2f}"
            row["total_wall_s"] = f"{total_s:.2f}"
            writer.writerow(row)
    print(f"\nWrote CSV: {path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Load test OpenAI streaming response calls using Bugsy's RESPONSE_PROMPT.",
    )
    parser.add_argument(
        "-c",
        "--concurrent-users",
        type=int,
        default=10,
        help="Number of concurrent OpenAI streaming requests to keep active.",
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
        default=90.0,
        help="Per-request timeout in seconds.",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.4,
        help="OpenAI temperature for response streaming.",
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
        default=DEFAULT_RESULTS_DIR / "openai_response_stream_load_test.csv",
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
