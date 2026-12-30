import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
import uvicorn

from app.api.memory_admin import router as memory_admin_router
from app.api.websocket_handler import LIVE_RECORDED_SESSIONS, logger_db, router as ws_router
from app.core.config import Config
from app.core.logging_config import setup_logging, uvicorn_log_level
from app.db.create_db import create_database_if_missing
from app.db.init_db import init_tables
from app.db.pool import get_pool, init_pool
from app.services.llm_service_open_ai import LLMService
from app.services.memory_service import memory_service
from app.services.realtime_session_cache import RealtimeSessionCache
from app.services.realtime_tools import load_kb
from app.services.session.session_service import SESSION_TIMEOUT_SECONDS
from app.services.speech_vad import load_silero
from app.services.transcription.redis_service import closeRedis, initRedis


config = Config()
setup_logging()
# Client wire dumps can contain tokens, transcripts or patient identifiers.
for transport in ("websockets", "httpx", "httpcore"):
    logging.getLogger(transport).setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


async def _stale_db_session_cleanup_loop():
    while True:
        try:
            ended_count = await logger_db.finish_stale_sessions(
                max_idle_seconds=SESSION_TIMEOUT_SECONDS,
                active_session_ids={str(session_id) for session_id in LIVE_RECORDED_SESSIONS},
            )
            if ended_count:
                logger.info("Ended stale inactive DB sessions count=%s", ended_count)
        except Exception:
            logger.exception("Stale DB session cleanup failed")
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(app):
    if config.TTS_BACKEND not in {"pocket", "kokoro", "google"}:
        raise RuntimeError("TTS_BACKEND must be pocket, kokoro, or google")
    if config.TTS_BACKEND == "google" and not config.GOOGLE_TTS_API_KEY:
        raise RuntimeError("GOOGLE_TTS_API_KEY is required when TTS_BACKEND=google")
    logger.info("Voice TTS backend=%s", config.TTS_BACKEND)
    app.state.silero = await asyncio.to_thread(load_silero)
    app.state.voice_kb = await asyncio.to_thread(load_kb)
    app.state.asr_timeout = config.ASR_TIMEOUT_S
    app.state.realtime_sessions = RealtimeSessionCache()
    await create_database_if_missing()
    await init_pool()
    agreement_llm = None
    try:
        if config.OPEN_AI_KEY:
            agreement_llm = LLMService(model=config.OPEN_AI_MODEL or "gpt-4.1-mini")
        app.state.classify_agreement = agreement_llm.classify_agreement if agreement_llm else None
        await init_tables()
        await initRedis(app)
        stale_sessions = asyncio.create_task(_stale_db_session_cleanup_loop())
        try:
            yield
        finally:
            stale_sessions.cancel()
            await asyncio.gather(stale_sessions, return_exceptions=True)
            await app.state.realtime_sessions.aclose()
            await closeRedis(app)
    finally:
        if agreement_llm is not None:
            await agreement_llm.client.close()
        pool = await get_pool()
        await pool.close()


app = FastAPI(title="Voice Agent Server", lifespan=lifespan)
app.include_router(ws_router)
app.include_router(memory_admin_router)


@app.get("/health")
async def health_check():
    memory_status = "disabled"
    if config.MEMORY_RETAIN_ENABLED or config.MEMORY_RECALL_ENABLED:
        try:
            memory_status = "healthy" if await asyncio.wait_for(memory_service.health(), 1.0) else "degraded"
        except TimeoutError:
            memory_status = "degraded"
    return {"status": "ok", "memory": memory_status}


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app", host="0.0.0.0", port=8091, reload=True,
        log_level=uvicorn_log_level(config.LOG_LEVEL), access_log=config.ENV != "prod",
    )
