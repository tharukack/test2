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
    "first_response_ms",
    "first_response_type",
    "final_response_ms",
    "final_response_type",
    "clean_items",
    "classification_items",
    "clean_retry",
    "clean_repaired",
    "clean_reask",
    "needs_web_search",
    "is_small_talk",
    "small_talk_cache_lookup_status",
    "small_talk_cache_lookup_hit",
    "multi_semantic_cache_status",
    "multi_semantic_cache_hit",
    "semantic_cache_status",
    "semantic_cache_hit",
    "semantic_cache_mode",
    "deterministic_combiner_status",
    "deterministic_combiner_selected_count",
    "deterministic_combiner_skipped_similar_count",
    "combinable_answer_status",
    "local_combiner_status",
    "openai_cache_combiner_status",
    "kb_item_count",
    "kb_context_count",
    "semantic_cache_multi_validation_status",
    "semantic_cache_multi_candidate_count",
    "semantic_cache_multi_index_size",
    "semantic_cache_multi_checked_count",
    "semantic_cache_multi_miss_index",
    "semantic_cache_multi_error_index",
]
FOCUSED_COLUMNS = [
    "timestamp",
    "request_id",
    "patient_id",
    "device_id",
    "source",
    "status",
    "route",
    "total_ms",
    "first_response_ms",
    "first_response_type",
    "final_response_ms",
    "final_response_type",
    "query_submit_prepare_ms",
    "query_manager_submit_ms",
    "query_manager_queue_wait_ms",
    "turn_setup_pipeline_ms",
    "classification_pipeline_ms",
    "direct_routing_pipeline_ms",
    "semantic_cache_pipeline_ms",
    "handle_general_intent_ms",
    "asr_await_final_ms",
    "normalize_fillers_ms",
    "keyword_correction_ms",
    "session_update_transcription_ms",
    "chat_history_commit_previous_temp_ms",
    "chat_history_clear_temp_ms",
    "session_update_previous_response_ms",
    "db_start_turn_ms",
    "db_start_turn_pool_acquire_ms",
    "db_start_turn_execute_ms",
    "small_talk_cache_lookup_ms",
    "chat_history_get_history_ms",
    "clean_classification_ms",
    "openai_clean_wait_ms",
    "openai_clean_request_ms",
    "openai_clean_retry_request_ms",
    "clean_retry",
    "clean_repaired",
    "clean_reask",
    "chat_history_add_user_temp_ms",
    "db_save_cleaning_classification_ms",
    "db_save_cleaning_classification_pool_acquire_ms",
    "db_save_cleaning_classification_execute_ms",
    "db_event_enqueue_cleaning_ms",
    "db_event_enqueue_cleaning_submit_ms",
    "direct_return_checks_ms",
    "semantic_cache_lookup_single_ms",
    "semantic_cache_embed_wait_ms",
    "semantic_cache_embed_execute_ms",
    "semantic_cache_single_embed_ms",
    "semantic_cache_single_search_ms",
    "semantic_cache_lookup_multi_ms",
    "semantic_cache_multi_validate_ms",
    "semantic_cache_multi_index_check_ms",
    "semantic_cache_multi_candidate_total_ms",
    "semantic_cache_multi_embed_ms",
    "semantic_cache_multi_embed_one_ms",
    "semantic_cache_multi_search_ms",
    "semantic_cache_multi_collect_results_ms",
    "semantic_cache_multi_mark_hits_ms",
    "semantic_cache_mark_multi_hits_ms",
    "semantic_cache_mark_hits_pool_acquire_ms",
    "semantic_cache_mark_hits_execute_ms",
    "db_event_enqueue_cache_ms",
    "websocket_send_ms",
    "semantic_cache_multi_response_send_ms",
    "semantic_cache_single_response_send_ms",
    "kb_search_ms",
    "chat_history_get_full_ms",
    "openai_cache_combiner_wait_ms",
    "openai_cache_combiner_first_response_ms",
    "openai_cache_combiner_openai_request_ms",
    "openai_cache_combiner_request_ms",
    "openai_combinable_answer_wait_ms",
    "openai_combinable_answer_request_ms",
    "semantic_cache_deterministic_combine_ms",
    "semantic_cache_deterministic_dedupe_ms",
    "local_combiner_semaphore_wait_ms",
    "local_combiner_request_ms",
    "openai_general_wait_ms",
    "openai_general_create_request_ms",
    "openai_general_first_token_ms",
    "openai_general_stream_read_ms",
    "openai_general_request_ms",
    "openai_general_stream_ms",
    "openai_web_wait_ms",
    "openai_web_search_request_ms",
    "openai_web_response_wait_ms",
    "openai_web_response_create_request_ms",
    "openai_web_response_first_token_ms",
    "openai_web_response_stream_read_ms",
    "openai_web_response_request_ms",
    "openai_web_stream_ms",
    "openai_agreement_wait_ms",
    "openai_agreement_request_ms",
    "chat_history_add_assistant_temp_ms",
    "db_finish_turn_ms",
    "db_finish_turn_pool_acquire_ms",
    "db_finish_turn_execute_ms",
    "db_event_enqueue_finish_turn_ms",
    "db_event_enqueue_messages_ms",
    "semantic_cache_save_ms",
    "semantic_cache_save_pool_acquire_ms",
    "semantic_cache_save_execute_ms",
    "semantic_cache_faiss_update_ms",
    "small_talk_cache_save_ms",
    "db_event_enqueue_small_talk_cache_ms",
    "small_talk_cache_lookup_status",
    "small_talk_cache_lookup_hit",
    "multi_semantic_cache_status",
    "multi_semantic_cache_hit",
    "semantic_cache_status",
    "semantic_cache_hit",
    "semantic_cache_mode",
    "deterministic_combiner_status",
    "deterministic_combiner_selected_count",
    "deterministic_combiner_skipped_similar_count",
    "combinable_answer_status",
    "local_combiner_status",
    "openai_cache_combiner_status",
    "semantic_cache_multi_validation_status",
    "semantic_cache_multi_candidate_count",
    "semantic_cache_multi_index_size",
    "semantic_cache_multi_checked_count",
    "semantic_cache_multi_miss_index",
    "semantic_cache_multi_error_index",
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


def export_jsonl_to_csv(input_path: Path, output_path: Path, all_columns: bool = False) -> int:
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

    if all_columns:
        fieldnames = base_columns + sorted(dynamic_columns)
    else:
        fieldnames = list(FOCUSED_COLUMNS)
        if any("query_preview" in row for row in rows):
            fieldnames.append("query_preview")

    with output_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export main server performance trace JSONL to a flat CSV."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--all-columns",
        action="store_true",
        help="Export every metadata and span column instead of the focused performance report.",
    )
    parser.add_argument(
        "--delete-input",
        action="store_true",
        help="Delete the input JSONL file after a successful CSV export.",
    )
    args = parser.parse_args()

    count = export_jsonl_to_csv(args.input, args.output, all_columns=args.all_columns)
    print(f"Exported {count} traces to {args.output}")
    if args.delete_input:
        args.input.unlink()
        print(f"Deleted input trace file {args.input}")


if __name__ == "__main__":
    main()
