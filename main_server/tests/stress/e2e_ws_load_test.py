#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
import uuid
import wave
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable


SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH_BYTES = 2
SUPPORTED_AUDIO_SUFFIXES = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".webm"}

# Edit these for quick local/server runs. CLI flags and environment variables still override them.
DEFAULT_WS_URL = "wss://enlisted-entwine-scarring.ngrok-free.dev/ws"
DEFAULT_WS_TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VySWQiOiJiZTAyZmQxZi00YWE3LTRmOTUtYjA1My05ODdiNjBlODE5ZTciLCJhdXRoUHJvdmlkZXIiOiJwYXRpZW50IiwiaWF0IjoxNzczODkxNzY0LCJleHAiOjE3NzM4OTE3NzR9.this_is_a_mock_token_for_testing_purposes_only"
DEFAULT_CHUNK_MS = 5000

SCRIPT_DIR = Path(__file__).resolve().parent
MAIN_SERVER_DIR = SCRIPT_DIR.parents[1]
DEFAULT_ENV_FILE = MAIN_SERVER_DIR / ".env"
DEFAULT_AUDIO_ROOT = SCRIPT_DIR
DEFAULT_RESULTS_DIR = SCRIPT_DIR / "results"

FILLER_RESPONSE_TYPES = {
    "status",
    "request_patient_info",
    "process_web_filler",
    "process_connectivity_filler",
}

TERMINAL_DIRECT_RESPONSE_TYPES = {
    "process_manual_rec",
    "process_sticker_order",
    "process_show_heart",
    "process_end_talk",
    "process_false_speech",
    "process_agreement",
    "process_open_dialer",
    "process_connect_human",
    "process_reconnect_reminder",
}

CATEGORY_ALIASES = {
    "smallTalk": "small_talk",
    "smalltalk": "small_talk",
    "hb": "heartbug",
    "int": "internet",
    "multi": "multi_intent",
    "mixed": "mixed",
}


@dataclass(frozen=True)
class AudioCase:
    id: str
    category: str
    path: Path


@dataclass
class TurnResult:
    run_id: str
    case_id: str
    category: str
    file_path: str
    patient_id: str
    request_id: str
    attempt: int
    status: str
    error: str
    audio_duration_s: float
    connect_ms: float | None
    audio_upload_ms: float | None
    audio_to_first_response_ms: float | None
    audio_to_final_response_ms: float | None
    total_ms: float | None
    first_response_type: str
    final_response_type: str
    response_chars: int
    response_text: str
    message_count: int


def monotonic_ms() -> float:
    return time.perf_counter() * 1000.0


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = int(round((pct / 100.0) * (len(ordered) - 1)))
    return ordered[index]


def fmt_ms(value: float | None) -> str:
    return "" if value is None else f"{value:.2f}"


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


def natural_sort_key(path: Path) -> list[Any]:
    import re

    parts: list[Any] = []
    for piece in re.split(r"(\d+)", path.name.lower()):
        parts.append(int(piece) if piece.isdigit() else piece)
    return parts


def discover_cases(audio_root: Path) -> list[AudioCase]:
    cases: list[AudioCase] = []
    for path in sorted(audio_root.rglob("*"), key=natural_sort_key):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_AUDIO_SUFFIXES:
            continue

        try:
            folder_name = path.relative_to(audio_root).parts[0]
        except IndexError:
            folder_name = "uncategorized"

        category = CATEGORY_ALIASES.get(folder_name, folder_name)
        case_id = f"{category}_{path.stem}"
        cases.append(AudioCase(id=case_id, category=category, path=path))

    return cases


def load_manifest(path: Path) -> list[AudioCase]:
    payload = json.loads(path.read_text("utf-8"))
    if not isinstance(payload, list):
        raise ValueError("Manifest must be a JSON list")

    cases: list[AudioCase] = []
    for index, item in enumerate(payload, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Manifest item {index} must be an object")
        audio_path = Path(str(item["path"])).expanduser()
        cases.append(
            AudioCase(
                id=str(item.get("id") or audio_path.stem),
                category=str(item.get("category") or "uncategorized"),
                path=audio_path,
            )
        )
    return cases


def decode_with_ffmpeg(path: Path, ffmpeg_bin: str) -> tuple[bytes, float]:
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(path),
        "-ac",
        str(CHANNELS),
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
        "pipe:1",
    ]
    completed = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    pcm = completed.stdout
    return pcm, len(pcm) / (SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH_BYTES)


def decode_wav_without_ffmpeg(path: Path) -> tuple[bytes, float]:
    with wave.open(str(path), "rb") as wav:
        if wav.getnchannels() != CHANNELS:
            raise ValueError("WAV is not mono; install ffmpeg so the script can downmix it")
        if wav.getframerate() != SAMPLE_RATE:
            raise ValueError("WAV is not 16 kHz; install ffmpeg so the script can resample it")
        if wav.getsampwidth() != SAMPLE_WIDTH_BYTES:
            raise ValueError("WAV is not 16-bit PCM; install ffmpeg so the script can convert it")
        frames = wav.readframes(wav.getnframes())
        duration_s = wav.getnframes() / float(wav.getframerate())
        return frames, duration_s


def decode_audio_to_pcm16(path: Path, ffmpeg_bin: str | None) -> tuple[bytes, float]:
    if ffmpeg_bin:
        return decode_with_ffmpeg(path, ffmpeg_bin)

    if path.suffix.lower() == ".wav":
        return decode_wav_without_ffmpeg(path)

    raise RuntimeError(
        f"{path} is {path.suffix}; install ffmpeg or pass --ffmpeg /path/to/ffmpeg "
        "to decode non-WAV clips"
    )


def make_chunks(pcm: bytes, chunk_ms: int | None) -> list[bytes]:
    if not chunk_ms or chunk_ms <= 0:
        return [pcm]

    bytes_per_ms = SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH_BYTES / 1000.0
    chunk_size = max(SAMPLE_WIDTH_BYTES, int(bytes_per_ms * chunk_ms))
    chunk_size -= chunk_size % SAMPLE_WIDTH_BYTES
    return [pcm[i : i + chunk_size] for i in range(0, len(pcm), chunk_size) if pcm[i : i + chunk_size]]


def build_patient_info_message(patient_id: str, device_id: str) -> dict[str, Any]:
    return {
        "type": "process_patient_info",
        "requestId": str(uuid.uuid4()),
        "patientId": patient_id,
        "deviceId": device_id,
        "data": {
            "firstName": "Stress",
            "lastName": "Tester",
            "preferredName": "Stress",
            "dob": "1970-01-01",
            "enrollmentEndDate": "2026-12-31",
            "referringDoctorName": "Load Test Doctor",
            "referringDoctorClinicName": "Load Test Clinic",
            "referringDoctorClinicMobile": "+61000000000",
            "mobileOs": "load-test",
            "appVersion": "stress",
            "mobileOsVersion": "stress",
        },
    }


def build_connectivity_message(patient_id: str, device_id: str, request_id: str) -> dict[str, Any]:
    return {
        "type": "process_connectivity_data",
        "requestId": request_id,
        "patientId": patient_id,
        "deviceId": device_id,
        "data": {
            "isBluetoothConnected": True,
            "isInternetConnected": True,
            "isLeadsConnected": True,
            "isBugDeviceConnected": True,
        },
    }


def build_audio_meta_message(
    patient_id: str,
    device_id: str,
    request_id: str,
    chunk_index: int,
    is_final: bool,
) -> dict[str, Any]:
    return {
        "type": "process_audio",
        "requestId": request_id,
        "patientId": patient_id,
        "deviceId": device_id,
        "data": {
            "chunkIndex": chunk_index,
            "isFinal": is_final,
        },
    }


async def connect_websocket(url: str, token: str, timeout_s: float):
    try:
        import websockets
    except ImportError as exc:
        raise RuntimeError("Missing dependency: pip install websockets") from exc

    headers = {"Authorization": f"Bearer {token}"}
    connect_kwargs = {
        "open_timeout": timeout_s,
        "close_timeout": 5,
        "max_size": 8 * 1024 * 1024,
    }

    try:
        return await websockets.connect(url, additional_headers=headers, **connect_kwargs)
    except TypeError:
        return await websockets.connect(url, extra_headers=headers, **connect_kwargs)


async def send_json(ws: Any, payload: dict[str, Any]) -> None:
    await ws.send(json.dumps(payload))


async def recv_json(ws: Any, timeout_s: float) -> dict[str, Any]:
    raw = await asyncio.wait_for(ws.recv(), timeout=timeout_s)
    if isinstance(raw, bytes):
        raise ValueError(f"Expected JSON text from websocket, got {len(raw)} bytes")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Expected websocket JSON object")
    return data


async def drain_initial_messages(ws: Any, timeout_s: float = 0.5) -> None:
    while True:
        try:
            await recv_json(ws, timeout_s)
        except asyncio.TimeoutError:
            return


async def send_audio_chunks(
    ws: Any,
    chunks: list[bytes],
    patient_id: str,
    device_id: str,
    request_id: str,
    real_time: bool,
) -> None:
    for chunk_index, chunk in enumerate(chunks):
        is_final = chunk_index == len(chunks) - 1
        await send_json(
            ws,
            build_audio_meta_message(
                patient_id=patient_id,
                device_id=device_id,
                request_id=request_id,
                chunk_index=chunk_index,
                is_final=is_final,
            ),
        )
        await ws.send(chunk)

        if real_time and not is_final:
            chunk_duration_s = len(chunk) / (SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH_BYTES)
            await asyncio.sleep(chunk_duration_s)


async def receive_until_done(
    ws: Any,
    patient_id: str,
    device_id: str,
    request_id: str,
    audio_end_ms: float,
    timeout_s: float,
) -> tuple[str, str, str, float | None, float | None, int, str]:
    first_response_type = ""
    final_response_type = ""
    first_response_ms: float | None = None
    final_response_ms: float | None = None
    response_parts: list[str] = []
    message_count = 0
    sent_connectivity = False

    deadline = time.perf_counter() + timeout_s
    while True:
        remaining = deadline - time.perf_counter()
        if remaining <= 0:
            response_text = "".join(response_parts).strip()
            return (
                "timeout",
                first_response_type,
                final_response_type,
                first_response_ms,
                final_response_ms,
                message_count,
                response_text,
            )

        try:
            message = await recv_json(ws, remaining)
        except asyncio.TimeoutError:
            response_text = "".join(response_parts).strip()
            return (
                "timeout",
                first_response_type,
                final_response_type,
                first_response_ms,
                final_response_ms,
                message_count,
                response_text,
            )

        message_count += 1
        msg_type = str(message.get("type") or "")
        msg_request_id = str(message.get("requestId") or "")
        data = message.get("data") if isinstance(message.get("data"), dict) else {}

        if msg_request_id and msg_request_id not in {request_id, "initial_msg", "request_patient_info_msg"}:
            continue

        if msg_type not in FILLER_RESPONSE_TYPES and first_response_ms is None:
            first_response_ms = monotonic_ms() - audio_end_ms
            first_response_type = msg_type

        if msg_type == "process_connectivity_filler" and not sent_connectivity:
            sent_connectivity = True
            await send_json(ws, build_connectivity_message(patient_id, device_id, request_id))
            continue

        if msg_type == "process_query_stream":
            chunk = str(data.get("chunk") or "")
            is_final = bool(data.get("isFinal"))
            if chunk:
                response_parts.append(chunk)
                if first_response_ms is None:
                    first_response_ms = monotonic_ms() - audio_end_ms
                    first_response_type = msg_type
            if is_final:
                final_response_type = msg_type
                final_response_ms = monotonic_ms() - audio_end_ms
                return (
                    "ok",
                    first_response_type or msg_type,
                    final_response_type,
                    first_response_ms,
                    final_response_ms,
                    message_count,
                    "".join(response_parts).strip(),
                )
            continue

        if msg_type in TERMINAL_DIRECT_RESPONSE_TYPES:
            final_response_type = msg_type
            final_response_ms = monotonic_ms() - audio_end_ms
            if isinstance(data, dict):
                message_text = data.get("message") or data.get("responseText")
                if message_text:
                    response_parts.append(str(message_text))
            return (
                "ok",
                first_response_type or msg_type,
                final_response_type,
                first_response_ms,
                final_response_ms,
                message_count,
                "".join(response_parts).strip(),
            )


class PersistentWsClient:
    def __init__(self, args: argparse.Namespace, worker_index: int):
        self.args = args
        self.worker_index = worker_index
        self.patient_id = f"{args.patient_prefix}-{worker_index + 1}-{uuid.uuid4().hex[:10]}"
        self.device_id = f"{args.device_prefix}-{worker_index + 1}-{uuid.uuid4().hex[:8]}"
        self.ws: Any | None = None

    def is_open(self) -> bool:
        if self.ws is None:
            return False

        closed = getattr(self.ws, "closed", None)
        if closed is not None:
            return not bool(closed)

        state = str(getattr(self.ws, "state", "")).upper()
        if "CLOSED" in state or "CLOSING" in state:
            return False

        return True

    async def ensure_connected(self) -> float:
        if self.is_open():
            return 0.0

        connect_start_ms = monotonic_ms()
        self.ws = await connect_websocket(
            self.args.url,
            self.args.token,
            self.args.connect_timeout_s,
        )
        connect_ms = monotonic_ms() - connect_start_ms

        await drain_initial_messages(self.ws)
        await send_json(self.ws, build_patient_info_message(self.patient_id, self.device_id))
        return connect_ms

    async def close(self) -> None:
        if self.ws is None:
            return

        try:
            await self.ws.close()
        except Exception:
            pass
        finally:
            self.ws = None

    async def reset(self) -> None:
        await self.close()


async def run_case(
    case: AudioCase,
    args: argparse.Namespace,
    pcm_cache: dict[Path, tuple[bytes, float]],
    attempt: int,
    run_id: str,
    client: PersistentWsClient,
) -> TurnResult:
    patient_id = client.patient_id
    device_id = client.device_id
    request_id = str(uuid.uuid4())
    connect_ms: float | None = None
    audio_upload_ms: float | None = None
    audio_to_first_response_ms: float | None = None
    audio_to_final_response_ms: float | None = None
    total_ms: float | None = None
    first_response_type = ""
    final_response_type = ""
    response_text = ""
    message_count = 0
    audio_duration_s = 0.0
    start_ms = monotonic_ms()
    stage = "start"

    try:
        stage = "prepare_audio"
        pcm, audio_duration_s = pcm_cache[case.path]
        chunks = make_chunks(pcm, args.chunk_ms)

        stage = "connect"
        connect_ms = await client.ensure_connected()
        ws = client.ws
        if ws is None:
            raise RuntimeError("websocket was not available after connect")

        stage = "audio_upload"
        audio_start_ms = monotonic_ms()
        await send_audio_chunks(
            ws=ws,
            chunks=chunks,
            patient_id=patient_id,
            device_id=device_id,
            request_id=request_id,
            real_time=args.real_time,
        )
        audio_end_ms = monotonic_ms()
        audio_upload_ms = audio_end_ms - audio_start_ms

        stage = "response_wait"
        (
            status,
            first_response_type,
            final_response_type,
            audio_to_first_response_ms,
            audio_to_final_response_ms,
            message_count,
            response_text,
        ) = await receive_until_done(
            ws=ws,
            patient_id=patient_id,
            device_id=device_id,
            request_id=request_id,
            audio_end_ms=audio_end_ms,
            timeout_s=args.response_timeout_s,
        )
        total_ms = monotonic_ms() - start_ms
        error = "" if status == "ok" else f"{stage}_{status}"
    except asyncio.TimeoutError:
        status = "timeout"
        error = f"{stage}_timeout"
        total_ms = monotonic_ms() - start_ms
        await client.reset()
    except Exception as exc:
        status = "error"
        error = f"{stage}: {type(exc).__name__}: {exc}"
        total_ms = monotonic_ms() - start_ms
        await client.reset()

    if status != "ok":
        await client.reset()

    return TurnResult(
        run_id=run_id,
        case_id=case.id,
        category=case.category,
        file_path=str(case.path),
        patient_id=patient_id,
        request_id=request_id,
        attempt=attempt,
        status=status,
        error=error,
        audio_duration_s=audio_duration_s,
        connect_ms=connect_ms,
        audio_upload_ms=audio_upload_ms,
        audio_to_first_response_ms=audio_to_first_response_ms,
        audio_to_final_response_ms=audio_to_final_response_ms,
        total_ms=total_ms,
        first_response_type=first_response_type,
        final_response_type=final_response_type,
        response_chars=len(response_text),
        response_text=response_text,
        message_count=message_count,
    )


async def run_all(cases: list[AudioCase], args: argparse.Namespace) -> list[TurnResult]:
    ffmpeg_bin = args.ffmpeg or shutil.which("ffmpeg")
    if not ffmpeg_bin:
        has_non_wav = any(case.path.suffix.lower() != ".wav" for case in cases)
        if has_non_wav:
            raise RuntimeError("ffmpeg is required because the selected cases include non-WAV files")

    print(f"Preparing {len(cases)} audio cases...")
    pcm_cache: dict[Path, tuple[bytes, float]] = {}
    for case in cases:
        pcm_cache[case.path] = decode_audio_to_pcm16(case.path, ffmpeg_bin)

    run_id = args.run_id or time.strftime("%Y%m%d_%H%M%S")
    results: list[TurnResult] = []

    def print_result(result: TurnResult) -> None:
        final_ms = fmt_ms(result.audio_to_final_response_ms)
        print(
            f"[{result.status}] {result.category}/{result.case_id} "
            f"attempt={result.attempt} final_ms={final_ms} type={result.final_response_type} "
            f"error={result.error}"
        )

    if args.duration_s and args.duration_s > 0:
        deadline = time.perf_counter() + args.duration_s

        async def duration_worker(worker_index: int) -> None:
            client = PersistentWsClient(args, worker_index)
            attempt = 1
            case_index = worker_index
            try:
                while time.perf_counter() < deadline:
                    case = cases[case_index % len(cases)]
                    case_index += args.concurrency
                    result = await run_case(case, args, pcm_cache, attempt, run_id, client)
                    results.append(result)
                    print_result(result)
                    attempt += 1
            finally:
                await client.close()

        await asyncio.gather(*(duration_worker(index) for index in range(args.concurrency)))
        return results

    jobs = [
        (case, attempt)
        for attempt in range(1, args.repeat + 1)
        for case in cases
    ]

    queue: asyncio.Queue[tuple[AudioCase, int] | None] = asyncio.Queue()
    for job in jobs:
        queue.put_nowait(job)
    for _ in range(args.concurrency):
        queue.put_nowait(None)

    async def worker(worker_index: int) -> None:
        client = PersistentWsClient(args, worker_index)
        try:
            while True:
                job = await queue.get()
                if job is None:
                    queue.task_done()
                    return

                case, attempt = job
                result = await run_case(case, args, pcm_cache, attempt, run_id, client)
                results.append(result)
                print_result(result)
                queue.task_done()
        finally:
            await client.close()

    await asyncio.gather(*(worker(index) for index in range(args.concurrency)))
    return results


def write_csv(path: Path, results: list[TurnResult]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(asdict(results[0]).keys()) if results else list(TurnResult.__dataclass_fields__.keys())
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for result in results:
            writer.writerow(asdict(result))


def summarize_group(results: list[TurnResult]) -> dict[str, Any]:
    successful = [r for r in results if r.status == "ok" and r.audio_to_final_response_ms is not None]
    final_values = [float(r.audio_to_final_response_ms) for r in successful if r.audio_to_final_response_ms is not None]
    first_values = [float(r.audio_to_first_response_ms) for r in successful if r.audio_to_first_response_ms is not None]
    total_values = [float(r.total_ms) for r in successful if r.total_ms is not None]

    return {
        "count": len(results),
        "success": len(successful),
        "error": len(results) - len(successful),
        "success_rate": round(len(successful) / len(results), 4) if results else 0,
        "first_response_p50_ms": percentile(first_values, 50),
        "first_response_p95_ms": percentile(first_values, 95),
        "final_response_p50_ms": percentile(final_values, 50),
        "final_response_p95_ms": percentile(final_values, 95),
        "final_response_p99_ms": percentile(final_values, 99),
        "total_p50_ms": percentile(total_values, 50),
        "total_p95_ms": percentile(total_values, 95),
        "avg_final_response_ms": statistics.mean(final_values) if final_values else None,
    }


def build_summary(results: list[TurnResult]) -> dict[str, Any]:
    categories = sorted({result.category for result in results})
    return {
        "overall": summarize_group(results),
        "by_category": {
            category: summarize_group([result for result in results if result.category == category])
            for category in categories
        },
    }


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), "utf-8")


def write_markdown(path: Path, summary: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# E2E Websocket Load Test Summary",
        "",
        "| group | count | success_rate | first_p50_ms | final_p50_ms | final_p95_ms | final_p99_ms | total_p95_ms |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    def add_row(name: str, data: dict[str, Any]) -> None:
        lines.append(
            "| {name} | {count} | {success_rate:.2%} | {first_p50} | {final_p50} | "
            "{final_p95} | {final_p99} | {total_p95} |".format(
                name=name,
                count=data["count"],
                success_rate=data["success_rate"],
                first_p50=fmt_ms(data["first_response_p50_ms"]),
                final_p50=fmt_ms(data["final_response_p50_ms"]),
                final_p95=fmt_ms(data["final_response_p95_ms"]),
                final_p99=fmt_ms(data["final_response_p99_ms"]),
                total_p95=fmt_ms(data["total_p95_ms"]),
            )
        )

    add_row("overall", summary["overall"])
    for category, data in summary["by_category"].items():
        add_row(category, data)

    path.write_text("\n".join(lines) + "\n", "utf-8")


def filter_cases(cases: Iterable[AudioCase], categories: set[str], limit: int | None) -> list[AudioCase]:
    selected = [case for case in cases if not categories or case.category in categories]
    if limit is not None and limit > 0:
        selected = selected[:limit]
    return selected


def category_counts(cases: Iterable[AudioCase]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for case in cases:
        counts[case.category] = counts.get(case.category, 0) + 1
    return dict(sorted(counts.items()))


def ask_text(label: str, default: str) -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"{label}{suffix}: ").strip()
    return value or default


def ask_int(label: str, default: int, minimum: int = 0) -> int:
    while True:
        raw = ask_text(label, str(default))
        try:
            value = int(raw)
        except ValueError:
            print("Please enter a whole number.")
            continue
        if value < minimum:
            print(f"Please enter a value >= {minimum}.")
            continue
        return value


def ask_float(label: str, default: float, minimum: float = 0.0) -> float:
    while True:
        raw = ask_text(label, str(default))
        try:
            value = float(raw)
        except ValueError:
            print("Please enter a number.")
            continue
        if value < minimum:
            print(f"Please enter a value >= {minimum}.")
            continue
        return value


def ask_bool(label: str, default: bool) -> bool:
    default_text = "y" if default else "n"
    while True:
        raw = ask_text(label, default_text).lower()
        if raw in {"y", "yes", "true", "1"}:
            return True
        if raw in {"n", "no", "false", "0"}:
            return False
        print("Please enter y or n.")


def parse_category_selection(raw: str, available: set[str]) -> list[str]:
    normalized = raw.strip()
    if not normalized or normalized.lower() == "all":
        return []

    selected = [
        CATEGORY_ALIASES.get(item.strip(), item.strip())
        for item in normalized.replace(";", ",").split(",")
        if item.strip()
    ]
    unknown = [category for category in selected if category not in available]
    if unknown:
        raise ValueError(f"Unknown categories: {', '.join(unknown)}")
    return selected


def apply_interactive_prompts(args: argparse.Namespace, all_cases: list[AudioCase]) -> None:
    counts = category_counts(all_cases)
    available = set(counts)
    available_text = ", ".join(f"{category}({count})" for category, count in counts.items())

    print("\nInteractive stress test setup")
    print(f"Available categories: {available_text}")
    print("Press Enter to keep the value shown in brackets.")
    print("Use a small dry run first, then increase concurrency once the baseline is stable.\n")

    default_categories = ",".join(args.category) if args.category else "all"
    while True:
        raw_categories = ask_text(
            "Categories to test, comma-separated or all. Example: small_talk,heartbug,multi_intent",
            default_categories,
        )
        try:
            args.category = parse_category_selection(raw_categories, available)
            break
        except ValueError as exc:
            print(exc)

    args.limit = ask_int(
        "Max clips after category filter, 0 for all. Recommended dry run: 1-3",
        args.limit,
        minimum=0,
    )
    args.concurrency = ask_int(
        "Concurrent users/patient sessions. Recommended: start 1, then 5, 10, 25",
        args.concurrency,
        minimum=1,
    )

    duration_minutes = ask_float(
        "Run duration in minutes, 0 to use repeat count. Recommended dry run: 0, soak: 10-60",
        args.duration_s / 60.0,
        minimum=0.0,
    )
    args.duration_s = duration_minutes * 60.0
    if args.duration_s <= 0:
        args.repeat = ask_int(
            "Repeat count per selected clip. Recommended dry run: 1, cache warm test: 2",
            args.repeat,
            minimum=1,
        )

    args.real_time = ask_bool(
        "Send audio in real time. y = realistic user speech, n = maximum pressure",
        args.real_time,
    )
    args.response_timeout_s = ask_float(
        "Response timeout seconds. Recommended: 120 for OpenAI/internet paths, 30-60 for cache-only",
        args.response_timeout_s,
        minimum=1.0,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run E2E websocket audio load tests against Bugsy and write latency reports."
    )
    parser.add_argument("--url", default=os.getenv("BUGSY_WS_URL", DEFAULT_WS_URL))
    parser.add_argument("--token", default=os.getenv("BUGSY_WS_TOKEN") or DEFAULT_WS_TOKEN)
    parser.add_argument("--env-file", default=str(DEFAULT_ENV_FILE))
    parser.add_argument("--audio-root", default=str(DEFAULT_AUDIO_ROOT))
    parser.add_argument("--manifest", default="")
    parser.add_argument("--category", action="append", default=[], help="Category to include; repeatable")
    parser.add_argument("--limit", type=int, default=0, help="Limit selected cases after filtering")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--duration-s", type=float, default=0.0, help="Run for this many seconds instead of fixed repeats")
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--chunk-ms", type=int, default=DEFAULT_CHUNK_MS, help="0 sends each clip as one final chunk")
    parser.add_argument("--real-time", action="store_true", help="Sleep between chunks using chunk duration")
    parser.add_argument("--connect-timeout-s", type=float, default=10.0)
    parser.add_argument("--response-timeout-s", type=float, default=120.0)
    parser.add_argument("--ffmpeg", default=os.getenv("FFMPEG_BIN", ""))
    parser.add_argument("--results-dir", default=str(DEFAULT_RESULTS_DIR))
    parser.add_argument("--run-id", default="")
    parser.add_argument("--patient-prefix", default="stress")
    parser.add_argument("--device-prefix", default="stress-device")
    parser.set_defaults(interactive=sys.stdin.isatty())
    prompt_group = parser.add_mutually_exclusive_group()
    prompt_group.add_argument("--prompt", dest="interactive", action="store_true", help="Ask run-specific settings before starting")
    prompt_group.add_argument("--no-prompt", dest="interactive", action="store_false", help="Use CLI/default settings without asking")
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    env_values = load_env_file(Path(args.env_file))
    if not args.token:
        args.token = (
            os.getenv("BUGSY_WS_TOKEN")
            or env_values.get("AUTH_TEST_BYPASS_TOKEN")
            or env_values.get("BUGSY_WS_TOKEN")
        )

    if not args.token:
        print(
            "Missing websocket token. Pass --token, set BUGSY_WS_TOKEN, or set AUTH_TEST_BYPASS_TOKEN "
            "in the env file used by --env-file.",
            file=sys.stderr,
        )
        return 2

    all_cases = load_manifest(Path(args.manifest)) if args.manifest else discover_cases(Path(args.audio_root))
    if args.interactive:
        apply_interactive_prompts(args, all_cases)

    categories = set(args.category)
    cases = filter_cases(all_cases, categories, args.limit or None)

    if not cases:
        print("No audio cases selected.", file=sys.stderr)
        return 2

    print(
        f"Running {len(cases)} cases repeat={args.repeat} concurrency={args.concurrency} "
        f"duration_s={args.duration_s} chunk_ms={args.chunk_ms} real_time={args.real_time} "
        f"session_mode=persistent url={args.url}"
    )

    results = asyncio.run(run_all(cases, args))
    results_dir = Path(args.results_dir)
    run_id = results[0].run_id if results else (args.run_id or time.strftime("%Y%m%d_%H%M%S"))

    csv_path = results_dir / f"e2e_latency_{run_id}.csv"
    summary_json_path = results_dir / f"e2e_latency_summary_{run_id}.json"
    summary_md_path = results_dir / f"e2e_latency_summary_{run_id}.md"

    write_csv(csv_path, results)
    summary = build_summary(results)
    write_json(summary_json_path, summary)
    write_markdown(summary_md_path, summary)

    print(f"\nWrote raw results: {csv_path}")
    print(f"Wrote summary JSON: {summary_json_path}")
    print(f"Wrote summary Markdown: {summary_md_path}")
    print(json.dumps(summary["overall"], indent=2))

    return 0 if all(result.status == "ok" for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
