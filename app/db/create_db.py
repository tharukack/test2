import asyncpg
from app.core.config import Config

config = Config()

async def create_database_if_missing():
    """
    Tries to create the target DB using admin credentials.
    Safe to call on startup.
    If no admin url provided, does nothing.
    """
    if not config.DATABASE_ADMIN_URL or not config.DB_NAME:
        print("ℹ️ DB_ADMIN_URL or DB_NAME not set — skipping DB create")
        return

    admin_conn = await asyncpg.connect(dsn=config.DATABASE_ADMIN_URL)
    try:
        exists = await admin_conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname=$1",
            config.DB_NAME
        )
        if not exists:
            # CREATE DATABASE cannot use bind params, so format carefully
            await admin_conn.execute(f'CREATE DATABASE "{config.DB_NAME}"')
            print(f"✅ Created database: {config.DB_NAME}")
        else:
            print(f"✅ Database already exists: {config.DB_NAME}")
    finally:
        await admin_conn.close()