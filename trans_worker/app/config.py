import os

def env(key, default=None, cast=str):
    val = os.getenv(key, default)
    return cast(val) if val is not None else None

ENV = env("ENV", "dev")

ASR_DEVICE = env("ASR_DEVICE", "cpu")
CUDA_VISIBLE_DEVICES = env("CUDA_VISIBLE_DEVICES", "")

ASR_BACKEND = env("ASR_BACKEND", "nemo").strip().lower()
ASR_MODEL = env("ASR_MODEL")

MAX_BATCH = env("ASR_MAX_BATCH", 32, int)
MAX_WAIT_MS = env("ASR_MAX_WAIT_MS", 20, int)
MAX_AUDIO_SEC = env("ASR_MAX_AUDIO_SEC", 160, float)

REDIS_HOST = env("REDIS_HOST", "redis")
REDIS_PORT = env("REDIS_PORT", 6379, int)

ASR_INPUT_STREAM_KEY = env("ASR_STREAM_KEY", "asr:input")
ASR_OUTPUT_STREAM_KEY = env("ASR_OUTPUT_STREAM_KEY", "asr:output")
# Bounded recent results for all server listeners; slower listeners can miss trimmed results.
ASR_OUTPUT_MAXLEN = env("ASR_OUTPUT_MAXLEN", 10000, int)
if ASR_OUTPUT_MAXLEN <= 0:
    raise ValueError("ASR_OUTPUT_MAXLEN must be positive")
GROUP = env("ASR_GROUP", "asr-group")
CONSUMER = env("ASR_CONSUMER", "worker-1")

STATE_TTL = env("ASR_STATE_TTL", 600, int)

LOG_LEVEL = env("LOG_LEVEL", "WARNING" if str(ENV).lower() == "prod" else "INFO")
