from __future__ import annotations

import asyncio
import json
import threading
import time
from contextlib import AbstractContextManager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


class _NoopSpan(AbstractContextManager):
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class NoopPerformanceTrace:
    enabled = False
    route: Optional[str] = None

    def span(self, name: str, **metadata: Any) -> _NoopSpan:
        return _NoopSpan()

    def set_query(self, text: Optional[str]) -> None:
        return None

    def set_metadata(self, **metadata: Any) -> None:
        return None

    def set_route(self, route: str) -> None:
        return None

    def set_status(self, status: str) -> None:
        return None

    def elapsed_ms(self) -> float:
        return 0.0

    def record_duration_ms(self, name: str, duration_ms: float, **metadata: Any) -> None:
        return None

    def record_first_response(self, response_type: str) -> None:
        return None

    def record_final_response(self, response_type: str) -> None:
        return None

    async def write_once(self) -> None:
        return None


class _PerformanceSpan(AbstractContextManager):
    def __init__(self, trace: "PerformanceTrace", name: str, metadata: dict[str, Any]):
        self.trace = trace
        self.name = name
        self.metadata = metadata
        self.started_at = 0.0

    def __enter__(self):
        self.started_at = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb):
        duration_ms = (time.perf_counter() - self.started_at) * 1000
        status = "error" if exc_type else "ok"
        metadata = dict(self.metadata)
        if exc_type:
            metadata["error_type"] = exc_type.__name__
        self.trace.record_duration_ms(self.name, duration_ms, status=status, **metadata)
        return False


class PerformanceTrace:
    _write_lock = threading.Lock()

    def __init__(
        self,
        *,
        request_id: Optional[str],
        patient_id: Optional[str],
        device_id: Optional[str],
        source: str,
        trace_dir: str,
        trace_file: str,
        include_text: bool,
    ):
        self.enabled = True
        self.request_id = request_id
        self.patient_id = patient_id
        self.device_id = device_id
        self.source = source
        self.trace_dir = Path(trace_dir)
        self.trace_file = trace_file
        self.include_text = include_text
        self.started_at = time.perf_counter()
        self.timestamp = datetime.now(timezone.utc).isoformat()
        self.status = "completed"
        self.route: Optional[str] = None
        self.metadata: dict[str, Any] = {}
        self.spans: list[dict[str, Any]] = []
        self._written = False

    def span(self, name: str, **metadata: Any) -> _PerformanceSpan:
        return _PerformanceSpan(self, name, metadata)

    def set_query(self, text: Optional[str]) -> None:
        text = text or ""
        words = text.split()
        self.metadata["query_chars"] = len(text)
        self.metadata["query_words"] = len(words)
        if self.include_text:
            self.metadata["query_preview"] = text[:240]

    def set_metadata(self, **metadata: Any) -> None:
        for key, value in metadata.items():
            if value is not None:
                self.metadata[key] = self._json_safe(value)

    def set_route(self, route: str) -> None:
        self.route = route

    def set_status(self, status: str) -> None:
        self.status = status

    def elapsed_ms(self) -> float:
        return (time.perf_counter() - self.started_at) * 1000

    def record_duration_ms(self, name: str, duration_ms: float, **metadata: Any) -> None:
        clean_metadata = {
            key: self._json_safe(value)
            for key, value in metadata.items()
            if value is not None
        }
        self.spans.append({
            "name": name,
            "duration_ms": round(duration_ms, 2),
            "metadata": clean_metadata,
        })

    def record_first_response(self, response_type: str) -> None:
        if "first_response_ms" in self.metadata:
            return

        duration_ms = round(self.elapsed_ms(), 2)
        self.metadata["first_response_ms"] = duration_ms
        self.metadata["first_response_type"] = response_type
        self.record_duration_ms("first_response", duration_ms, response_type=response_type)

    def record_final_response(self, response_type: str) -> None:
        duration_ms = round(self.elapsed_ms(), 2)
        self.metadata["final_response_ms"] = duration_ms
        self.metadata["final_response_type"] = response_type
        self.record_duration_ms("final_response", duration_ms, response_type=response_type)

    async def write_once(self) -> None:
        if self._written:
            return
        self._written = True
        await asyncio.to_thread(self._write_sync)

    def _write_sync(self) -> None:
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        path = self.trace_dir / self.trace_file
        record = {
            "type": "turn_performance",
            "version": 1,
            "timestamp": self.timestamp,
            "request_id": self.request_id,
            "patient_id": self.patient_id,
            "device_id": self.device_id,
            "source": self.source,
            "status": self.status,
            "route": self.route,
            "total_ms": round(self.elapsed_ms(), 2),
            "metadata": self.metadata,
            "spans": self.spans,
        }
        line = json.dumps(record, separators=(",", ":"), ensure_ascii=False)
        with self._write_lock:
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def _json_safe(self, value: Any) -> Any:
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        if isinstance(value, (list, tuple)):
            return [self._json_safe(item) for item in value]
        if isinstance(value, dict):
            return {str(key): self._json_safe(item) for key, item in value.items()}
        return str(value)


class PerformanceTraceService:
    def __init__(self, config):
        self.config = config
        self._noop = NoopPerformanceTrace()

    def noop(self) -> NoopPerformanceTrace:
        return self._noop

    def create(
        self,
        *,
        request_id: Optional[str],
        patient_id: Optional[str],
        device_id: Optional[str],
        source: str,
    ) -> PerformanceTrace | NoopPerformanceTrace:
        if not self.config.PERFORMANCE_TRACE_ENABLED:
            return self._noop

        return PerformanceTrace(
            request_id=request_id,
            patient_id=patient_id,
            device_id=device_id,
            source=source,
            trace_dir=self.config.PERFORMANCE_TRACE_DIR,
            trace_file=self.config.PERFORMANCE_TRACE_FILE,
            include_text=self.config.PERFORMANCE_TRACE_INCLUDE_TEXT,
        )
