from __future__ import annotations

import argparse
import csv
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional


MAIN_SERVER_DIR = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = MAIN_SERVER_DIR / "performance_logs" / "turn_performance.csv"
DEFAULT_OUTPUT = MAIN_SERVER_DIR / "performance_logs" / "turn_performance_report.md"
DEFAULT_OPENAI_CLEAN = MAIN_SERVER_DIR / "tests" / "stress" / "results" / "openai_clean_load_test.csv"
DEFAULT_OPENAI_RESPONSE = MAIN_SERVER_DIR / "tests" / "stress" / "results" / "openai_response_stream_load_test.csv"


Row = dict[str, str]


@dataclass(frozen=True)
class Stat:
    count: int
    avg: float
    p50: float
    p90: float
    p95: float
    max_value: float


def value(row: Row, column: str) -> Optional[float]:
    raw = row.get(column)
    if raw is None or raw == "":
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def value_or_zero(row: Row, column: str) -> float:
    return value(row, column) or 0.0


def sum_columns(row: Row, columns: Iterable[str]) -> Optional[float]:
    seen = False
    total = 0.0
    for column in columns:
        item = value(row, column)
        if item is not None:
            seen = True
            total += item
    return total if seen else None


def percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    index = int(round((pct / 100.0) * (len(sorted_values) - 1)))
    return sorted_values[index]


def stats(values: Iterable[Optional[float]]) -> Optional[Stat]:
    clean_values = sorted(v for v in values if v is not None)
    if not clean_values:
        return None
    return Stat(
        count=len(clean_values),
        avg=sum(clean_values) / len(clean_values),
        p50=statistics.median(clean_values),
        p90=percentile(clean_values, 90),
        p95=percentile(clean_values, 95),
        max_value=max(clean_values),
    )


def fmt_ms(item: Optional[float]) -> str:
    if item is None:
        return "-"
    return f"{item:,.0f}"


def fmt_stat(item: Optional[Stat]) -> str:
    if item is None:
        return "| 0 | - | - | - | - | - |"
    return (
        f"| {item.count} | {fmt_ms(item.avg)} | {fmt_ms(item.p50)} | "
        f"{fmt_ms(item.p90)} | {fmt_ms(item.p95)} | {fmt_ms(item.max_value)} |"
    )


def read_csv(path: Path) -> list[Row]:
    if not path.exists():
        raise FileNotFoundError(f"CSV not found: {path}")
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def phase_query_prepare(row: Row) -> Optional[float]:
    return value(row, "query_submit_prepare_ms")


def phase_turn_start(row: Row) -> Optional[float]:
    return value(row, "turn_setup_pipeline_ms")


def phase_turn_start_wait(row: Row) -> Optional[float]:
    return value(row, "db_start_turn_pool_acquire_ms")


def phase_turn_start_execute(row: Row) -> Optional[float]:
    return value(row, "db_start_turn_execute_ms")


def phase_asr(row: Row) -> Optional[float]:
    return value(row, "asr_await_final_ms")


def phase_clean_openai(row: Row) -> Optional[float]:
    return value(row, "openai_clean_request_ms") or value(row, "clean_classification_ms")


def phase_clean_openai_wait(row: Row) -> Optional[float]:
    return value(row, "openai_clean_wait_ms")


def phase_clean_enqueue(row: Row) -> Optional[float]:
    return (
        value(row, "db_event_enqueue_cleaning_ms")
        or value(row, "db_event_enqueue_cleaning_submit_ms")
    )


def phase_clean_db_wait(row: Row) -> Optional[float]:
    return value(row, "db_save_cleaning_classification_pool_acquire_ms")


def phase_clean_db_execute(row: Row) -> Optional[float]:
    return value(row, "db_save_cleaning_classification_execute_ms")


def phase_semantic_lookup(row: Row) -> Optional[float]:
    route = row.get("route")
    if route in {"semantic_cache_multi_combined", "semantic_cache_multi_deterministic_combined"}:
        return value(row, "semantic_cache_lookup_multi_ms")
    if route == "semantic_cache_single":
        return value(row, "semantic_cache_lookup_single_ms")
    return value(row, "semantic_cache_pipeline_ms")


def phase_kb_search(row: Row) -> Optional[float]:
    return value(row, "kb_search_ms")


def phase_history_for_response(row: Row) -> Optional[float]:
    return value(row, "chat_history_get_full_ms")


def phase_response_openai(row: Row) -> Optional[float]:
    route = row.get("route")
    if route == "semantic_cache_multi_deterministic_combined":
        return value(row, "semantic_cache_deterministic_combine_ms")
    if route == "semantic_cache_multi_combined":
        return (
            value(row, "openai_cache_combiner_openai_request_ms")
            or value(row, "openai_cache_combiner_request_ms")
        )
    if route == "general_web_search":
        return sum_columns(
            row,
            [
                "openai_web_search_request_ms",
                "openai_web_response_request_ms",
            ],
        ) or value(row, "openai_web_stream_ms")
    return value(row, "openai_general_request_ms") or value(row, "openai_general_stream_ms")


def phase_response_openai_wait(row: Row) -> Optional[float]:
    route = row.get("route")
    if route == "semantic_cache_multi_deterministic_combined":
        return None
    if route == "semantic_cache_multi_combined":
        return value(row, "openai_cache_combiner_wait_ms")
    if route == "general_web_search":
        return sum_columns(row, ["openai_web_wait_ms", "openai_web_response_wait_ms"])
    return value(row, "openai_general_wait_ms")


def phase_response_first_token(row: Row) -> Optional[float]:
    route = row.get("route")
    if route == "semantic_cache_multi_deterministic_combined":
        return None
    if route == "semantic_cache_multi_combined":
        return value(row, "openai_cache_combiner_first_response_ms")
    if route == "general_web_search":
        return value(row, "openai_web_response_first_token_ms")
    return value(row, "openai_general_first_token_ms")


def phase_post_response_save(row: Row) -> Optional[float]:
    return sum_columns(
        row,
        [
            "chat_history_add_assistant_temp_ms",
            "small_talk_cache_save_ms",
            "db_event_enqueue_finish_turn_ms",
            "db_event_enqueue_messages_ms",
        ],
    )


def phase_post_response_wait(row: Row) -> Optional[float]:
    return value(row, "db_finish_turn_pool_acquire_ms")


def phase_post_response_execute(row: Row) -> Optional[float]:
    return value(row, "db_finish_turn_execute_ms")


def phase_websocket_send(row: Row) -> Optional[float]:
    return value(row, "websocket_send_ms")


PHASES: list[tuple[str, Callable[[Row], Optional[float]]]] = [
    ("query_prepare_redis_session", phase_query_prepare),
    ("turn_start_db", phase_turn_start),
    ("turn_start_db_pool_wait", phase_turn_start_wait),
    ("turn_start_db_execute", phase_turn_start_execute),
    ("asr_wait", phase_asr),
    ("clean_openai_semaphore_wait", phase_clean_openai_wait),
    ("clean_openai_full", phase_clean_openai),
    ("clean_db_pool_wait", phase_clean_db_wait),
    ("clean_db_execute", phase_clean_db_execute),
    ("clean_db_event_enqueue", phase_clean_enqueue),
    ("semantic_cache_lookup", phase_semantic_lookup),
    ("kb_search", phase_kb_search),
    ("history_for_response", phase_history_for_response),
    ("response_openai_semaphore_wait", phase_response_openai_wait),
    ("response_first_token", phase_response_first_token),
    ("response_openai_stream_or_combiner", phase_response_openai),
    ("websocket_send", phase_websocket_send),
    ("post_response_save", phase_post_response_save),
    ("finish_turn_db_pool_wait", phase_post_response_wait),
    ("finish_turn_db_execute", phase_post_response_execute),
]

WAIT_METRICS: list[tuple[str, Callable[[Row], Optional[float]]]] = [
    ("query_manager_queue_wait", lambda row: value(row, "query_manager_queue_wait_ms")),
    ("asr_wait_final", phase_asr),
    ("openai_clean_semaphore_wait", phase_clean_openai_wait),
    ("openai_response_semaphore_wait", phase_response_openai_wait),
    ("db_start_turn_pool_wait", phase_turn_start_wait),
    ("db_clean_pool_wait", phase_clean_db_wait),
    ("db_finish_turn_pool_wait", phase_post_response_wait),
    ("semantic_cache_embed_wait", lambda row: value(row, "semantic_cache_embed_wait_ms")),
    ("openai_combinable_answer_wait", lambda row: value(row, "openai_combinable_answer_wait_ms")),
]

PROCESSING_METRICS: list[tuple[str, Callable[[Row], Optional[float]]]] = [
    ("openai_clean_request", phase_clean_openai),
    ("openai_response_request", phase_response_openai),
    ("openai_response_first_token", phase_response_first_token),
    ("openai_combinable_answer_request", lambda row: value(row, "openai_combinable_answer_request_ms")),
    ("db_start_turn_execute", phase_turn_start_execute),
    ("db_clean_execute", phase_clean_db_execute),
    ("db_finish_turn_execute", phase_post_response_execute),
    ("redis_session_query_prepare", phase_query_prepare),
    ("redis_clean_event_enqueue", phase_clean_enqueue),
    ("redis_small_talk_cache_enqueue", lambda row: value(row, "db_event_enqueue_small_talk_cache_ms")),
    ("redis_history_for_response", phase_history_for_response),
    ("semantic_cache_lookup", phase_semantic_lookup),
    ("semantic_cache_deterministic_combine", lambda row: value(row, "semantic_cache_deterministic_combine_ms")),
    ("semantic_cache_deterministic_dedupe", lambda row: value(row, "semantic_cache_deterministic_dedupe_ms")),
    ("kb_search", phase_kb_search),
    ("websocket_send", phase_websocket_send),
    ("post_response_save", phase_post_response_save),
]


def group_by(rows: Iterable[Row], key: str) -> dict[str, list[Row]]:
    grouped: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        grouped[row.get(key) or "(blank)"].append(row)
    return dict(grouped)


def stat_line(name: str, rows: list[Row], extractor: Callable[[Row], Optional[float]]) -> str:
    return f"| {name} {fmt_stat(stats(extractor(row) for row in rows))}"


def build_route_report(route: str, rows: list[Row]) -> list[str]:
    lines = [f"### Route: `{route}` ({len(rows)} turns)", ""]
    lines.append("| phase | n | avg ms | p50 ms | p90 ms | p95 ms | max ms |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    lines.append(stat_line("total_turn", rows, lambda row: value(row, "total_ms")))
    lines.append(stat_line("first_response", rows, lambda row: value(row, "first_response_ms")))
    lines.append(stat_line("final_response", rows, lambda row: value(row, "final_response_ms")))
    for phase_name, extractor in PHASES:
        lines.append(stat_line(phase_name, rows, extractor))
    lines.append("")
    return lines


def build_slowest_turns(rows: list[Row], limit: int) -> list[str]:
    sorted_rows = sorted(rows, key=lambda row: value_or_zero(row, "total_ms"), reverse=True)[:limit]
    lines = [f"## Slowest {len(sorted_rows)} Turns", ""]
    lines.append(
        "| route | total | first | asr | clean | semantic | kb | history | response | enqueue | request_id |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for row in sorted_rows:
        semantic = phase_semantic_lookup(row)
        response = phase_response_openai(row)
        enqueue = phase_clean_enqueue(row)
        lines.append(
            "| "
            f"{row.get('route') or '-'} | "
            f"{fmt_ms(value(row, 'total_ms'))} | "
            f"{fmt_ms(value(row, 'first_response_ms'))} | "
            f"{fmt_ms(phase_asr(row))} | "
            f"{fmt_ms(phase_clean_openai(row))} | "
            f"{fmt_ms(semantic)} | "
            f"{fmt_ms(phase_kb_search(row))} | "
            f"{fmt_ms(phase_history_for_response(row))} | "
            f"{fmt_ms(response)} | "
            f"{fmt_ms(enqueue)} | "
            f"`{row.get('request_id') or ''}` |"
        )
    lines.append("")
    return lines


def build_global_bottlenecks(rows: list[Row]) -> list[str]:
    ranked: list[tuple[str, Optional[Stat]]] = []
    for phase_name, extractor in PHASES:
        ranked.append((phase_name, stats(extractor(row) for row in rows)))
    ranked = sorted(
        ranked,
        key=lambda item: (item[1].p90 if item[1] is not None else -1.0),
        reverse=True,
    )

    lines = ["## Biggest Bottlenecks By P90", ""]
    lines.append("| phase | n | avg ms | p50 ms | p90 ms | p95 ms | max ms |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for name, item in ranked:
        lines.append(f"| {name} {fmt_stat(item)}")
    lines.append("")
    return lines


def build_metric_group(
    title: str,
    rows: list[Row],
    metrics: list[tuple[str, Callable[[Row], Optional[float]]]],
) -> list[str]:
    lines = [f"## {title}", ""]
    lines.append("| metric | n | avg ms | p50 ms | p90 ms | p95 ms | max ms |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for name, extractor in metrics:
        lines.append(stat_line(name, rows, extractor))
    lines.append("")
    return lines


def build_openai_comparison(clean_path: Path, response_path: Path) -> list[str]:
    lines = ["## Direct OpenAI Baselines", ""]
    lines.append("| test | n | avg ms | p50 ms | p90 ms | p95 ms | max ms |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")

    if clean_path.exists():
        rows = [row for row in read_csv(clean_path) if row.get("status") == "ok"]
        lines.append(
            stat_line("clean_load_test_latency", rows, lambda row: value(row, "latency_ms"))
        )
    else:
        lines.append(f"| clean_load_test_latency | 0 | missing `{clean_path}` | - | - | - | - |")

    if response_path.exists():
        rows = [row for row in read_csv(response_path) if row.get("status") == "ok"]
        lines.append(
            stat_line("response_stream_first_token", rows, lambda row: value(row, "first_token_ms"))
        )
        lines.append(
            stat_line("response_stream_total", rows, lambda row: value(row, "total_ms"))
        )
    else:
        lines.append(f"| response_stream_total | 0 | missing `{response_path}` | - | - | - | - |")

    lines.append("")
    return lines


def build_report(
    rows: list[Row],
    *,
    input_path: Path,
    top: int,
    clean_path: Optional[Path],
    response_path: Optional[Path],
) -> str:
    completed = [row for row in rows if row.get("status") == "completed"]
    status_counts = Counter(row.get("status") or "(blank)" for row in rows)
    route_counts = Counter(row.get("route") or "(blank)" for row in rows)

    lines = [
        "# Performance Trace Summary",
        "",
        f"Input: `{input_path}`",
        "",
        "## Counts",
        "",
        f"- rows: `{len(rows)}`",
        f"- completed: `{len(completed)}`",
        f"- statuses: `{dict(status_counts)}`",
        f"- routes: `{dict(route_counts)}`",
        "",
        "## How To Read This",
        "",
        "- `first_response_ms` is from the start of the server turn, so it includes ASR, cleaning, cache, KB, and response generation.",
        "- `*_wait_ms` OpenAI columns are semaphore wait times only.",
        "- `*_request_ms` OpenAI columns are actual OpenAI request/lifecycle timings.",
        "- DB pool wait and DB execute are shown separately where the server records both.",
        "- Redis and websocket metrics are operation timings; there is no separate app semaphore for them.",
        "- ASR is measured as server wait-for-final time. Worker-side ASR processing is outside this main-server trace.",
        "- `clean_openai_full` uses `openai_clean_request_ms` when available, otherwise it falls back to the older `clean_classification_ms` span.",
        "- `response_openai_stream_or_combiner` uses route-aware OpenAI spans, or deterministic combine time for deterministic cache routes.",
        "- Some raw CSV spans are nested. This report uses route-aware phase columns to avoid the worst double-counting.",
        "",
    ]

    lines.extend(build_global_bottlenecks(completed))
    lines.extend(build_metric_group("Wait Times", completed, WAIT_METRICS))
    lines.extend(build_metric_group("Actual Processing And IO Times", completed, PROCESSING_METRICS))

    if clean_path is not None and response_path is not None:
        lines.extend(build_openai_comparison(clean_path, response_path))

    lines.append("## Route Breakdown")
    lines.append("")
    for route, route_rows in sorted(group_by(completed, "route").items()):
        lines.extend(build_route_report(route, route_rows))

    lines.extend(build_slowest_turns(completed, top))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create a readable Markdown summary from exported turn performance CSV."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--top", type=int, default=10, help="Number of slowest turns to include.")
    parser.add_argument(
        "--no-openai-baseline",
        action="store_true",
        help="Do not include direct OpenAI load test baseline CSVs.",
    )
    parser.add_argument("--openai-clean", type=Path, default=DEFAULT_OPENAI_CLEAN)
    parser.add_argument("--openai-response", type=Path, default=DEFAULT_OPENAI_RESPONSE)
    args = parser.parse_args()

    rows = read_csv(args.input)
    clean_path = None if args.no_openai_baseline else args.openai_clean
    response_path = None if args.no_openai_baseline else args.openai_response
    report = build_report(
        rows,
        input_path=args.input,
        top=args.top,
        clean_path=clean_path,
        response_path=response_path,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report + "\n", encoding="utf-8")
    print(f"Wrote performance summary: {args.output}")


if __name__ == "__main__":
    main()
