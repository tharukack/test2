import asyncpg
import logging

from app.core.config import Config

config = Config()
logger = logging.getLogger(__name__)

async def create_database_if_missing():
    """
    Tries to create the target DB using admin credentials.
    Safe to call on startup.
    If no admin url provided, does nothing.
    """
    if not config.db_url:
        logger.info("DB_ADMIN_URL or DB_NAME not set; skipping DB create")
        return

    admin_conn = await asyncpg.connect(dsn=config.db_url)
    try:
        exists = await admin_conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname=$1",
            config.DB_NAME
        )
        if not exists:
            # CREATE DATABASE cannot use bind params, so format carefully
            await admin_conn.execute(f'CREATE DATABASE "{config.DB_NAME}"')
            logger.info("Created database: %s", config.DB_NAME)
        else:
            logger.info("Database already exists: %s", config.DB_NAME)
    finally:
        await admin_conn.close()
