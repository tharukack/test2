from pathlib import Path
from app.db.pool import get_pool

async def init_tables():
    pool = await get_pool()
    schema_path = Path(__file__).parent / "schema.sql"
    schema_sql = schema_path.read_text(encoding="utf-8")

    async with pool.acquire() as conn:
        await conn.execute(schema_sql)

    print("✅ DB tables ensured")