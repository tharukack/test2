import os
import base64
import time
import uuid
import redis

# ---------- Config (override via env) ----------
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6380"))

IN_STREAM = os.getenv("ASR_STREAM_KEY", "asr:input")
OUT_STREAM = os.getenv("ASR_OUTPUT_STREAM_KEY", "asr:output")

AUDIO_PATH = os.getenv("AUDIO_PATH", "test.wav")
CHUNK_INDEX = int(os.getenv("CHUNK_INDEX", "0"))
IS_FINAL = os.getenv("IS_FINAL", "1")  # "1" or "0"

READ_BLOCK_MS = int(os.getenv("READ_BLOCK_MS", "5000"))  # block waiting for output
TIMEOUT_S = float(os.getenv("TIMEOUT_S", "60"))          # total timeout

def push_and_read_stream():
    r = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)

    session_id = str(uuid.uuid4())
    utterance_id = str(uuid.uuid4())

    # Read wav bytes and base64 encode (matches worker decode_audio())
    with open(AUDIO_PATH, "rb") as f:
        wav_bytes = f.read()
    audio_b64 = base64.b64encode(wav_bytes).decode("utf-8")

    msg = {
        "session_id": session_id,
        "utterance_id": utterance_id,
        "chunk_index": str(CHUNK_INDEX),
        "is_final": str(IS_FINAL),
        "audio_b64": audio_b64,
        "ts": str(int(time.time())),
    }

    # ---- Push to input stream ----
    t_push = time.perf_counter()
    msg_id = r.xadd(IN_STREAM, msg)

    print("✅ Pushed audio chunk")
    print("  redis:", f"{REDIS_HOST}:{REDIS_PORT}")
    print("  in_stream:", IN_STREAM)
    print("  out_stream:", OUT_STREAM)
    print("  msg_id:", msg_id)
    print("  session_id:", session_id)
    print("  utterance_id:", utterance_id)
    print("  chunk_index:", CHUNK_INDEX)
    print("  is_final:", IS_FINAL)

    # ---- Read results from OUT_STREAM ----
    print("\nWaiting for matching transcript event...\n")

    deadline = time.time() + TIMEOUT_S
    last_id = "$"  # start from "now" (ignore old results)

    while time.time() < deadline:
        resp = r.xread({OUT_STREAM: last_id}, count=100, block=READ_BLOCK_MS)

        if not resp:
            continue

        for stream_name, entries in resp:
            for entry_id, data in entries:
                last_id = entry_id

                # Match our request
                if (
                    data.get("session_id") == session_id
                    and data.get("utterance_id") == utterance_id
                    and str(data.get("chunk_index")) == str(CHUNK_INDEX)
                ):
                    t_done = time.perf_counter()
                    latency_ms = (t_done - t_push) * 1000.0

                    print("=== TRANSCRIPT ===")
                    print(data.get("text", ""))

                    print("\n=== STATS ===")
                    print(f"Round-trip latency: {latency_ms:.1f} ms (push -> output event)")
                    print("Event fields:", list(data.keys()))
                    return

    print("❌ Timed out waiting for ASR output event.")
    print("Check:")
    print(" - ASR worker running and writing to output stream:", OUT_STREAM)
    print(" - Your worker XADDs {session_id, utterance_id, chunk_index, text}")

if __name__ == "__main__":
    push_and_read_stream()