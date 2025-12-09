from fastapi import FastAPI
from app.api.websocket_handler import router as ws_router
import uvicorn
from app.core.logging_config import setup_logging
import logging

from contextlib import asynccontextmanager
from app.db.create_db import create_database_if_missing
from app.db.pool import init_pool, get_pool
from app.db.init_db import init_tables

setup_logging(logging.DEBUG)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # ---- startup ----
    # await create_database_if_missing()
    await init_pool()
    await init_tables()

    yield  # app runs here

    # ---- shutdown ----
    try:
        p = await get_pool()
    except RuntimeError:
        p = None

    if p is not None:
        await p.close()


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
    