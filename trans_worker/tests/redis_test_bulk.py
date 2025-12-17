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
NUM_REQ = int(os.getenv("NUM_REQ", "10"))
SEND_EVERY_MS = int(os.getenv("SEND_EVERY_MS", "100"))

CHUNK_INDEX = int(os.getenv("CHUNK_INDEX", "0"))
IS_FINAL = os.getenv("IS_FINAL", "1")  # "1" or "0"

TIMEOUT_S = float(os.getenv("TIMEOUT_S", "60"))
READ_BLOCK_MS = int(os.getenv("READ_BLOCK_MS", "2000"))  # XREAD block time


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


def main():
    r = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)

    # Read WAV bytes once and base64 encode once
    with open(AUDIO_PATH, "rb") as f:
        wav_bytes = f.read()
    audio_b64 = base64.b64encode(wav_bytes).decode("utf-8")

    print(f"Sending {NUM_REQ} requests every {SEND_EVERY_MS} ms...")
    print("redis:", f"{REDIS_HOST}:{REDIS_PORT}")
    print("in_stream:", IN_STREAM)
    print("out_stream:", OUT_STREAM)
    print("audio:", AUDIO_PATH)
    print()

    # Track requests by a correlation key
    # corr = f"{session_id}:{utterance_id}:{chunk_index}"
    requests = []
    pending = {}

    t_start = time.perf_counter()
    next_send = t_start

    # Start reading OUT_STREAM from "now" to avoid old messages
    last_out_id = "$"

    # ---- Send phase ----
    for i in range(NUM_REQ):
        now = time.perf_counter()
        if now < next_send:
            time.sleep(next_send - now)

        session_id = str(uuid.uuid4())
        utterance_id = str(uuid.uuid4())
        corr = f"{session_id}:{utterance_id}:{CHUNK_INDEX}"

        msg = {
            "session_id": session_id,
            "utterance_id": utterance_id,
            "chunk_index": str(CHUNK_INDEX),
            "is_final": str(IS_FINAL),
            "audio_b64": audio_b64,
            "ts": str(int(time.time())),
        }

        t_push = time.perf_counter()
        msg_id = r.xadd(IN_STREAM, msg)

        req = {
            "i": i,
            "msg_id": msg_id,
            "session_id": session_id,
            "utterance_id": utterance_id,
            "chunk_index": str(CHUNK_INDEX),
            "corr": corr,
            "t_push": t_push,
            "latency_ms": None,
            "text": None,
        }
        requests.append(req)
        pending[corr] = req

        print(f"[push {i:02d}] msg_id={msg_id} corr={corr}")

        next_send += SEND_EVERY_MS / 1000.0

    print("\nReading results from output stream...\n")

    # ---- Read phase ----
    deadline = time.time() + TIMEOUT_S

    while pending and time.time() < deadline:
        resp = r.xread({OUT_STREAM: last_out_id}, count=200, block=READ_BLOCK_MS)

        if not resp:
            continue

        for _, entries in resp:
            for entry_id, data in entries:
                last_out_id = entry_id

                # build correlation key from output event
                s = data.get("session_id")
                u = data.get("utterance_id")
                cidx = str(data.get("chunk_index"))

                if not s or not u:
                    continue

                corr = f"{s}:{u}:{cidx}"
                if corr not in pending:
                    continue

                req = pending[corr]
                t_done = time.perf_counter()
                req["latency_ms"] = (t_done - req["t_push"]) * 1000.0
                req["text"] = data.get("text", "")

                print(
                    f"[done {req['i']:02d}] latency={req['latency_ms']:.1f} ms  "
                    f"text={(req['text'] or '')[:60]}"
                )

                del pending[corr]

    # ---- Summary ----
    done_lat = [r["latency_ms"] for r in requests if r["latency_ms"] is not None]
    failed = [r for r in requests if r["latency_ms"] is None]

    print("\n=== SUMMARY ===")
    print(f"Total sent:   {NUM_REQ}")
    print(f"Completed:    {len(done_lat)}")
    print(f"Timed out:    {len(failed)}")

    if done_lat:
        print(f"p50 latency:  {percentile(done_lat, 50):.1f} ms")
        print(f"p95 latency:  {percentile(done_lat, 95):.1f} ms")
        print(f"max latency:  {max(done_lat):.1f} ms")

    if failed:
        print("\nTimed out indexes:", [r["i"] for r in failed])
        print("First timed-out corr:", failed[0]["corr"])


if __name__ == "__main__":
    main()