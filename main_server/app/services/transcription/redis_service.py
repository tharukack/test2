import redis.asyncio as redis
from app.core.config import Config
from app.services.transcription.asr_runtime import UtteranceRegistry
from app.services.transcription.asr_out_listener import AsrOutListener
from fastapi import FastAPI
import asyncio
import base64
import time
from app.services.transcription.asr_redis_client import AsrRedisClient

config = Config()

async def initRedis(app: FastAPI):

    app.state.redis = redis.Redis(host=config.REDIS_HOST, port=config.REDIS_PORT, decode_responses=True)

    ## Set registory
    app.state.asr_registry = UtteranceRegistry(ttl_s=600)

    ## Set Output listner
    app.state.asr_listener = AsrOutListener(
        r=app.state.redis,
        out_stream=config.ASR_OUTPUT_STREAM_KEY,   # e.g. "asr:out"
        registry=app.state.asr_registry,
        block_ms=config.ASR_READ_BLOCK_MS
    )
    await app.state.asr_listener.start()
    app.state.cleanup_task = asyncio.create_task(app.state.asr_registry.cleanup_loop())

    ## Set redis client
    app.state.asr_client = AsrRedisClient(
        redis_client=app.state.redis,
        in_stream=config.ASR_INPUT_STREAM_KEY,
    )


async def closeRedis(app: FastAPI):
    await app.state.asr_listener.stop()
    app.state.cleanup_task.cancel()
    await app.state.redis.close()



