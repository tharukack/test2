"""Expire ASR input audio, including unread and pending requests."""
import logging
import threading

import redis

from config import ASR_INPUT_STREAM_KEY, GROUP, REDIS_HOST, REDIS_PORT

logger = logging.getLogger("asr_worker")
AUDIO_RETENTION_SECONDS = 3600
CLEANUP_INTERVAL_SECONDS = 60


def discard_audio(client, message_ids):
    if not message_ids:
        return
    with client.pipeline(transaction=True) as pipe:
        pipe.xack(ASR_INPUT_STREAM_KEY, GROUP, *message_ids)
        pipe.xdel(ASR_INPUT_STREAM_KEY, *message_ids)
        pipe.execute()


def remove_expired_audio(client):
    seconds, microseconds = client.time()
    cutoff_ms = seconds * 1000 + microseconds // 1000 - AUDIO_RETENTION_SECONDS * 1000
    # Exclusive boundary: only IDs older than the cutoff are expired.
    boundary = f"({cutoff_ms}-0"
    removed = 0
    while True:
        entries = client.xrange(ASR_INPUT_STREAM_KEY, min="-", max=boundary, count=500)
        if not entries:
            break
        discard_audio(client, [message_id for message_id, _ in entries])
        removed += len(entries)

    # Also clear old pending IDs whose payload was deleted by earlier cleanup.
    while True:
        pending = client.xpending_range(ASR_INPUT_STREAM_KEY, GROUP,
                                        min="-", max=boundary, count=500)
        if not pending:
            break
        client.xack(ASR_INPUT_STREAM_KEY, GROUP,
                    *[entry["message_id"] for entry in pending])
    if removed:
        logger.info("Expired %s ASR audio entries older than one hour", removed)


def start_audio_retention():
    def run():
        client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True,
                             socket_connect_timeout=5, socket_timeout=10)
        pause = threading.Event()
        while True:
            try:
                remove_expired_audio(client)
            except redis.RedisError:
                logger.exception("ASR audio retention cleanup failed; will retry")
            pause.wait(CLEANUP_INTERVAL_SECONDS)

    threading.Thread(target=run, name="asr-audio-retention", daemon=True).start()
