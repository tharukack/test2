import redis.asyncio as redis
from app.core.config import Config
from app.services.transcription.asr_runtime import UtteranceRegistry
from app.services.transcription.asr_out_listener import AsrOutListener
from fastapi import FastAPI
import asyncio
import logging
from app.services.transcription.asr_redis_client import AsrRedisClient

config = Config()
logger = logging.getLogger(__name__)

REDIS_RETRY_DELAY_SECONDS = 5


async def _wait_for_redis(client: redis.Redis, name: str):
    while True:
        try:
            await client.ping()
            logger.info("⚡️ %s Redis is ready", name)
            return
        except redis.RedisError as exc:
            logger.warning(
                "%s Redis is unavailable. Retrying in %s seconds. error=%s",
                name,
                REDIS_RETRY_DELAY_SECONDS,
                exc,
            )
            await asyncio.sleep(REDIS_RETRY_DELAY_SECONDS)

async def initRedis(app: FastAPI):
    app.state.asr_redis = redis.Redis(
        host=config.ASR_REDIS_HOST,
        port=config.ASR_REDIS_PORT,
        decode_responses=True,
    )
    app.state.app_redis = redis.Redis(
        host=config.APP_REDIS_HOST,
        port=config.APP_REDIS_PORT,
        decode_responses=True,
    )
    app.state.db_write_redis = redis.Redis(
        host=config.DB_WRITE_REDIS_HOST,
        port=config.DB_WRITE_REDIS_PORT,
        decode_responses=True,
    )

    await _wait_for_redis(app.state.asr_redis, "ASR")
    await _wait_for_redis(app.state.app_redis, "APP")
    await _wait_for_redis(app.state.db_write_redis, "DB write")

    ## Set registory
    app.state.asr_registry = UtteranceRegistry(ttl_s=600)

    ## Set Output listner
    app.state.asr_listener = AsrOutListener(
        r=app.state.asr_redis,
        out_stream=config.ASR_OUTPUT_STREAM_KEY,   # e.g. "asr:out"
        registry=app.state.asr_registry,
        block_ms=config.ASR_READ_BLOCK_MS
    )
    await app.state.asr_listener.start()
    app.state.cleanup_task = asyncio.create_task(app.state.asr_registry.cleanup_loop())

    ## Set redis client
    app.state.asr_client = AsrRedisClient(
        redis_client=app.state.asr_redis,
        in_stream=config.ASR_INPUT_STREAM_KEY,
    )


async def closeRedis(app: FastAPI):
    await app.state.asr_listener.stop()
    app.state.cleanup_task.cancel()
    await app.state.asr_redis.close()
    await app.state.app_redis.close()
    await app.state.db_write_redis.close()
