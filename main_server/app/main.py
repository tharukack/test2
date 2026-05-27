from fastapi import FastAPI
from app.api.websocket_handler import router as ws_router, session_manager, chat_history, semantic_cache, db_write_events
import uvicorn
from app.core.logging_config import setup_logging
import logging
import asyncio

from contextlib import asynccontextmanager
from app.db.create_db import create_database_if_missing
from app.db.pool import init_pool, get_pool
from app.db.init_db import init_tables
from app.services.transcription.redis_service import initRedis, closeRedis


setup_logging(logging.DEBUG)
logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # ---- startup ----
    await create_database_if_missing()
    await init_pool()
    await init_tables()
    await semantic_cache.start()
    await initRedis(app)
    chat_history.set_client(app.state.app_redis)
    session_manager.set_client(app.state.app_redis)
    db_write_events.set_client(app.state.app_redis)
    app.state.session_cleanup_task = asyncio.create_task(session_manager.cleanup_loop())

    yield  # app runs here

    # ---- shutdown ----
    app.state.session_cleanup_task.cancel()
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
        log_level="info" if True else "info",
    )
    
