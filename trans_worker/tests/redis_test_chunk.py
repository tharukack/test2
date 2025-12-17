import os
import time
import uuid
import base64
import redis
import numpy as np
import soundfile as sf

# ---------- Config (override via env) ----------
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6380"))

IN_STREAM = os.getenv("ASR_STREAM_KEY", "asr:input")
OUT_STREAM = os.getenv("ASR_OUTPUT_STREAM", "asr:output")

AUDIO_PATH = os.getenv("AUDIO_PATH", "test.wav")
CHUNK_SEC = float(os.getenv("CHUNK_SEC", "5.0"))

# if you want to simulate “while talking”, set e.g. 0.1 or 0.2 seconds
SEND_GAP_SEC = float(os.getenv("SEND_GAP_SEC", "0.0"))

TIMEOUT_S = float(os.getenv("TIMEOUT_S", "120"))
READ_BLOCK_MS = int(os.getenv("READ_BLOCK_MS", "2000"))

TARGET_SR = int(os.getenv("TARGET_SR", "16000"))

# If your worker expects audio_b64 = WAV bytes (current worker does sf.read(BytesIO(raw)))
# keep this True. If later you switch to raw PCM16, change both ends together.
ENCODE_AS_WAV_BYTES = True


def percentile(values, p):
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    if f == c:
        return s[f]
    return s[f] + (s[c] - s[f]) * (k - f)


def to_mono(x: np.ndarray) -> np.ndarray:
    if x.ndim == 1:
        return x
    # (N, C) -> take first channel
    return x[:, 0]


def resample_linear(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    """Simple resampler (linear interp). Good enough for testing."""
    if sr_in == sr_out:
        return x
    dur = len(x) / sr_in
    n_out = int(round(dur * sr_out))
    t_in = np.linspace(0.0, dur, num=len(x), endpoint=False)
    t_out = np.linspace(0.0, dur, num=n_out, endpoint=False)
    return np.interp(t_out, t_in, x).astype(np.float32)


def wav_bytes_from_float32(audio_f32: np.ndarray, sr: int) -> bytes:
    import io
    buf = io.BytesIO()
    sf.write(buf, audio_f32, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def chunk_audio(audio: np.ndarray, sr: int, chunk_sec: float):
    chunk_len = int(round(chunk_sec * sr))
    chunks = []
    for start in range(0, len(audio), chunk_len):
        end = min(start + chunk_len, len(audio))
        chunks.append(audio[start:end])
    return chunks


def main():
    r = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)

    # Load audio
    audio, sr = sf.read(AUDIO_PATH, dtype="float32", always_2d=True)
    audio = to_mono(audio)

    # Resample to 16k if needed
    if sr != TARGET_SR:
        audio = resample_linear(audio, sr, TARGET_SR)
        sr = TARGET_SR

    total_dur = len(audio) / sr

    # Split into chunks
    chunks = chunk_audio(audio, sr, CHUNK_SEC)
    n = len(chunks)

    print("redis:", f"{REDIS_HOST}:{REDIS_PORT}")
    print("in_stream:", IN_STREAM)
    print("out_stream:", OUT_STREAM)
    print("audio:", AUDIO_PATH)
    print(f"sample_rate: {sr}")
    print(f"total_dur:   {total_dur:.2f}s")
    print(f"chunk_sec:   {CHUNK_SEC:.2f}s  -> {n} chunks")
    print(f"send_gap:    {SEND_GAP_SEC:.3f}s")
    print()

    session_id = str(uuid.uuid4())
    utterance_id = str(uuid.uuid4())

    # start output reading from "now" so we ignore old results
    last_out_id = "$"

    # Track requests
    pending = {}
    results = []

    # ---- Push chunks ----
    for i, c in enumerate(chunks):
        is_final = "1" if (i == n - 1) else "0"

        if ENCODE_AS_WAV_BYTES:
            raw = wav_bytes_from_float32(c, sr)
        else:
            # not used with your current worker
            raw = c.tobytes()

        audio_b64 = base64.b64encode(raw).decode("utf-8")

        msg = {
            "session_id": session_id,
            "utterance_id": utterance_id,
            "chunk_index": str(i),
            "is_final": is_final,
            "audio_b64": audio_b64,
            "ts": str(int(time.time())),
        }

        t_push = time.perf_counter()
        msg_id = r.xadd(IN_STREAM, msg)

        corr = f"{session_id}:{utterance_id}:{i}"
        pending[corr] = {
            "chunk_index": i,
            "msg_id": msg_id,
            "t_push": t_push,
            "latency_ms": None,
            "text": None,
        }

        print(f"[push {i:03d}/{n-1:03d}] msg_id={msg_id} is_final={is_final}")

        if SEND_GAP_SEC > 0:
            time.sleep(SEND_GAP_SEC)

    print("\nReading results...\n")

    # ---- Read results ----
    deadline = time.time() + TIMEOUT_S

    while pending and time.time() < deadline:
        resp = r.xread({OUT_STREAM: last_out_id}, count=200, block=READ_BLOCK_MS)
        if not resp:
            continue

        for _, entries in resp:
            for entry_id, data in entries:
                last_out_id = entry_id

                s = data.get("session_id")
                u = data.get("utterance_id")
                cidx = data.get("chunk_index")
                if not s or not u or cidx is None:
                    continue

                corr = f"{s}:{u}:{cidx}"
                if corr not in pending:
                    continue

                rec = pending[corr]
                t_done = time.perf_counter()
                rec["latency_ms"] = (t_done - rec["t_push"]) * 1000.0
                rec["text"] = data.get("text", "")

                print(f"[done {int(cidx):03d}] latency={rec['latency_ms']:.1f} ms  text={(rec['text'] or '')[:60]}")
                results.append(rec)
                del pending[corr]

    # ---- Summary ----
    done_lat = [x["latency_ms"] for x in results if x["latency_ms"] is not None]
    timed_out = list(pending.values())

    print("\n=== SUMMARY ===")
    print(f"Chunks sent:   {n}")
    print(f"Completed:     {len(done_lat)}")
    print(f"Timed out:     {len(timed_out)}")

    if done_lat:
        print(f"p50 latency:   {percentile(done_lat, 50):.1f} ms")
        print(f"p95 latency:   {percentile(done_lat, 95):.1f} ms")
        print(f"max latency:   {max(done_lat):.1f} ms")

    # Optional: show reconstructed text (naive concat)
    # (for your use-case you said punctuation/merge not critical)
    results_sorted = sorted(results, key=lambda x: x["chunk_index"])
    full_text = " ".join([(x["text"] or "").strip() for x in results_sorted if x.get("text")])
    print("\n=== NAIVE FULL TEXT (concat) ===")
    print(full_text[:2000])  # cap printing


if __name__ == "__main__":
    main()