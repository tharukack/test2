import base64
import logging
import time
import json
import redis
import torch
import soundfile as sf
import io
from collections import defaultdict
import os
from config import *
import numpy as np
from audio_retention import AUDIO_RETENTION_SECONDS, discard_audio, start_audio_retention

logging.basicConfig(
    level=getattr(logging, str(LOG_LEVEL).upper(), logging.INFO),
    format="[%(asctime)s] %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("asr_worker")

if str(ENV).lower() == "prod":
    for noisy_logger in ["nemo", "pytorch_lightning", "torch", "urllib3"]:
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)

# =========================
# Redis
# =========================
r = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)

# Create consumer group
try:
    r.xgroup_create(ASR_INPUT_STREAM_KEY, GROUP, id="0", mkstream=True)
except redis.exceptions.ResponseError:
    pass

groups = r.xinfo_groups(ASR_INPUT_STREAM_KEY)
if any(group["name"] != GROUP for group in groups):
    raise RuntimeError("ASR input cleanup requires a single consumer group; found another group")

# Run cleanup independently of model loading and transcription work.
start_audio_retention()

# =========================
# Load ASR model
# =========================

if ASR_DEVICE == "cuda":
    os.environ["CUDA_VISIBLE_DEVICES"] = CUDA_VISIBLE_DEVICES
    if not torch.cuda.is_available():
        raise RuntimeError("ASR_DEVICE=cuda but CUDA is not available")
    device = "cuda"
else:
    device = "cpu"

logger.info("Loading ASR model=%s backend=%s device=%s", ASR_MODEL, ASR_BACKEND, device)

if ASR_BACKEND == "cohere":
    from cohere_asr import CohereASR

    asr_model = CohereASR(ASR_MODEL, device)
elif ASR_BACKEND == "nemo":
    import nemo.collections.asr as nemo_asr

    asr_model = nemo_asr.models.ASRModel.from_pretrained(ASR_MODEL)
    asr_model.to(device).eval()
else:
    raise ValueError("ASR_BACKEND must be nemo or cohere")

logger.info("ASR ready model=%s backend=%s device=%s", ASR_MODEL, ASR_BACKEND, device)

# =========================
# Helpers
# =========================
def decode_audio(data: dict):
    raw = base64.b64decode(data["audio_b64"])
    fmt = (data.get("audio_format") or "wav").lower()
    sr = int(data.get("sample_rate") or 16000)
    ch = int(data.get("channels") or 1)

    if fmt == "wav":
        audio, file_sr = sf.read(io.BytesIO(raw), dtype="float32", always_2d=False)
        if file_sr != sr:
            # optionally resample here (but ideally send correct sr)
            sr = file_sr
        if audio.ndim > 1:
            audio = audio[:, 0]
        return audio.astype(np.float32), sr

    if fmt == "pcm16":
        # raw little-endian signed int16
        pcm = np.frombuffer(raw, dtype=np.int16)

        if ch > 1:
            pcm = pcm.reshape(-1, ch)[:, 0]  # take mono

        audio = (pcm.astype(np.float32) / 32768.0)
        return audio, sr

    raise ValueError(f"Unsupported audio_format={fmt}")

def now():
    return int(time.time())

def nemo_to_text(x):
    # NeMo can return Hypothesis objects
    if isinstance(x, str):
        return x
    if hasattr(x, "text"):
        return x.text
    if isinstance(x, (list, tuple)) and len(x) > 0:
        y = x[0]
        return y.text if hasattr(y, "text") else str(y)
    return str(x)

# =========================
# Main loop
# =========================
while True:
    batch = []
    meta = []

    start = time.time()

    while len(batch) < MAX_BATCH and (time.time() - start) * 1000 < MAX_WAIT_MS:
        msgs = r.xreadgroup(
            GROUP,
            CONSUMER,
            {ASR_INPUT_STREAM_KEY: ">"},
            count=MAX_BATCH - len(batch),
            block=5
        )

        if not msgs:
            continue

        for _, entries in msgs:
            for msg_id, data in entries:
                if time.time() * 1000 - int(msg_id.split("-", 1)[0]) >= AUDIO_RETENTION_SECONDS * 1000:
                    discard_audio(r, [msg_id])
                    logger.info("Skipped expired ASR audio msg_id=%s", msg_id)
                    continue
                try:
                    audio, sr = decode_audio(data)
                    if ASR_BACKEND == "cohere":
                        audio = asr_model.prepare_audio(audio, sr)
                    batch.append(audio)
                    meta.append((msg_id, data))
                except Exception as e:
                    # Discard invalid audio as well as acknowledging it.
                    with r.pipeline(transaction=True) as pipe:
                        pipe.xack(ASR_INPUT_STREAM_KEY, GROUP, msg_id)
                        pipe.xdel(ASR_INPUT_STREAM_KEY, msg_id)
                        pipe.execute()
                    logger.warning("Bad ASR message msg_id=%s error=%s", msg_id, e)

    if not batch:
        continue

    # =========================
    # Run ASR
    # =========================
    if ASR_BACKEND == "cohere":
        texts = asr_model.transcribe(batch)
    else:
        raw_texts = asr_model.transcribe(batch, batch_size=len(batch))
        texts = [nemo_to_text(t) for t in raw_texts]

    # -------- Publish results --------
    for text, (msg_id, data) in zip(texts, meta):
        if time.time() * 1000 - int(msg_id.split("-", 1)[0]) >= AUDIO_RETENTION_SECONDS * 1000:
            discard_audio(r, [msg_id])
            logger.info("Discarded expired ASR result msg_id=%s", msg_id)
            continue
        out_event = {
            "session_id": data["session_id"],
            "utterance_id": data["utterance_id"],
            "chunk_index": data["chunk_index"],
            "is_final": data["is_final"],
            "text": text,
            "ts": str(now()),
        }

        # Keep the result available before removing the large audio payload.
        # Input is a work queue owned by this consumer group; output is broadcast.
        # Publish separately: a failed XADD must never acknowledge/delete input.
        r.xadd(ASR_OUTPUT_STREAM_KEY, out_event,
               maxlen=ASR_OUTPUT_MAXLEN, approximate=True)
        with r.pipeline(transaction=True) as pipe:
            pipe.xack(ASR_INPUT_STREAM_KEY, GROUP, msg_id)
            pipe.xdel(ASR_INPUT_STREAM_KEY, msg_id)
            pipe.execute()

    logger.debug("Processed ASR batch size=%s", len(batch))
