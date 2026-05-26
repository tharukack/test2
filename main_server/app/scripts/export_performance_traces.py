from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


DEFAULT_INPUT = Path("performance_logs") / "turn_performance.jsonl"
DEFAULT_OUTPUT = Path("performance_logs") / "turn_performance.csv"
BASE_METADATA_COLUMNS = [
    "query_chars",
    "query_words",
    "turn_id",
    "turn_status",
    "response_chars",
    "clean_items",
    "classification_items",
    "needs_web_search",
    "is_small_talk",
    "small_talk_cache_lookup_status",
    "small_talk_cache_lookup_hit",
    "multi_semantic_cache_status",
    "multi_semantic_cache_hit",
    "semantic_cache_status",
    "semantic_cache_hit",
    "semantic_cache_mode",
    "local_combiner_status",
    "kb_item_count",
    "kb_context_count",
]


def _flatten_trace(record: dict[str, Any]) -> tuple[dict[str, Any], set[str]]:
    metadata = record.get("metadata") or {}
    row = {
        "timestamp": record.get("timestamp"),
        "request_id": record.get("request_id"),
        "patient_id": record.get("patient_id"),
        "device_id": record.get("device_id"),
        "source": record.get("source"),
        "status": record.get("status"),
        "route": record.get("route"),
        "total_ms": record.get("total_ms"),
    }

    for key in BASE_METADATA_COLUMNS:
        row[key] = metadata.get(key)

    if "query_preview" in metadata:
        row["query_preview"] = metadata.get("query_preview")

    span_totals: dict[str, float] = defaultdict(float)
    span_counts: dict[str, int] = defaultdict(int)

    for span in record.get("spans") or []:
        name = span.get("name")
        if not name:
            continue
        span_totals[name] += float(span.get("duration_ms") or 0)
        span_counts[name] += 1

    span_columns: set[str] = set()
    for name, duration_ms in span_totals.items():
        duration_key = f"{name}_ms"
        count_key = f"{name}_count"
        row[duration_key] = round(duration_ms, 2)
        row[count_key] = span_counts[name]
        span_columns.add(duration_key)
        span_columns.add(count_key)

    return row, span_columns


def export_jsonl_to_csv(input_path: Path, output_path: Path) -> int:
    rows: list[dict[str, Any]] = []
    dynamic_columns: set[str] = set()

    if not input_path.exists():
        raise FileNotFoundError(f"Performance trace file not found: {input_path}")

    with input_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            row, span_columns = _flatten_trace(record)
            rows.append(row)
            dynamic_columns.update(span_columns)

    output_path.parent.mkdir(parents=True, exist_ok=True)

    base_columns = [
        "timestamp",
        "request_id",
        "patient_id",
        "device_id",
        "source",
        "status",
        "route",
        "total_ms",
    ] + BASE_METADATA_COLUMNS
    if any("query_preview" in row for row in rows):
        base_columns.append("query_preview")

    fieldnames = base_columns + sorted(dynamic_columns)
    with output_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export main server performance trace JSONL to a flat CSV."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    count = export_jsonl_to_csv(args.input, args.output)
    print(f"Exported {count} traces to {args.output}")


if __name__ == "__main__":
    main()
