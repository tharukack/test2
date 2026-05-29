from fastapi import FastAPI
from app.api.websocket_handler import router as ws_router, session_manager, chat_history, semantic_cache, small_talk_cache, db_write_events
import uvicorn
from app.core.config import Config
from app.core.logging_config import setup_logging, uvicorn_log_level
import logging
import asyncio

from contextlib import asynccontextmanager
from app.db.create_db import create_database_if_missing
from app.db.pool import init_pool, get_pool
from app.db.init_db import init_tables
from app.scripts.backfill_semantic_cache_combinable_answers import backfill_combinable_answers
from app.services.transcription.redis_service import initRedis, closeRedis


config = Config()
setup_logging()
logger = logging.getLogger(__name__)
STARTUP_COMBINABLE_BACKFILL_LIMIT = 100
STARTUP_COMBINABLE_BACKFILL_CONCURRENCY = 2


async def _backfill_combinable_answers_on_startup() -> None:
    try:
        counts = await backfill_combinable_answers(
            limit=STARTUP_COMBINABLE_BACKFILL_LIMIT,
            dry_run=False,
            concurrency=STARTUP_COMBINABLE_BACKFILL_CONCURRENCY,
        )
        if counts.get("updated", 0) > 0:
            await semantic_cache.reload_faiss_index()
            logger.info("Semantic cache FAISS reloaded after combinable answer backfill")
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Startup semantic cache combinable answer backfill failed")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # ---- startup ----
    await create_database_if_missing()
    await init_pool()
    await init_tables()
    await semantic_cache.start()
    await small_talk_cache.start()
    await initRedis(app)
    chat_history.set_client(app.state.app_redis)
    session_manager.set_client(app.state.app_redis)
    db_write_events.set_client(app.state.db_write_redis)
    app.state.session_cleanup_task = asyncio.create_task(session_manager.cleanup_loop())
    app.state.semantic_cache_combinable_backfill_task = asyncio.create_task(
        _backfill_combinable_answers_on_startup()
    )

    yield  # app runs here

    # ---- shutdown ----
    app.state.session_cleanup_task.cancel()
    app.state.semantic_cache_combinable_backfill_task.cancel()
    try:
        await app.state.semantic_cache_combinable_backfill_task
    except asyncio.CancelledError:
        pass
    try:
        await db_write_events.drain_background_tasks()
    except Exception:
        logger.exception("Failed to drain background DB write events during shutdown")
    await small_talk_cache.stop()
    await semantic_cache.stop()

    try:
        p = await get_pool()
    except RuntimeError:
        p = None

    if p is not None:
        await p.close()

    try:
        await closeRedis(app)
    except RuntimeError:
        logger.error("Error while terminating redis listner")


app = FastAPI(title="Voice Agent Server", lifespan=lifespan)

app.include_router(ws_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}

if __name__ == "__main__":
    # Run server with dynamic config
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8091,
        reload=True,
        log_level=uvicorn_log_level(config.LOG_LEVEL),
        access_log=config.ENV != "prod",
    )
    
