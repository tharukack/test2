from __future__ import annotations

import argparse
import asyncio
import logging
import uuid
from dataclasses import dataclass

from app.core.logging_config import setup_logging
from app.db.pool import get_pool, init_pool
from app.services.llm_service_open_ai import LLMService


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CacheRow:
    cache_id: uuid.UUID
    response_text: str


async def fetch_rows(limit: int) -> list[CacheRow]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT cache_id, final_response_text
            FROM semantic_response_cache
            WHERE active = TRUE
              AND expires_at > NOW()
              AND (combinable_answer IS NULL OR BTRIM(combinable_answer) = '')
            ORDER BY updated_at DESC NULLS LAST, created_at DESC
            LIMIT $1
            """,
            limit,
        )

    return [
        CacheRow(
            cache_id=row["cache_id"],
            response_text=row["final_response_text"],
        )
        for row in rows
    ]


async def update_combinable_answer(cache_id: uuid.UUID, combinable_answer: str) -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE semantic_response_cache
            SET combinable_answer = $2,
                updated_at = NOW()
            WHERE cache_id = $1
            """,
            cache_id,
            combinable_answer,
        )


async def process_row(
    row: CacheRow,
    *,
    llm: LLMService,
    semaphore: asyncio.Semaphore,
    dry_run: bool,
) -> tuple[str, uuid.UUID]:
    async with semaphore:
        combinable_answer, status = await llm.generate_combinable_answer(row.response_text)
        if combinable_answer is None:
            return status, row.cache_id

        if dry_run:
            logger.info(
                "DRY RUN cache_id=%s combinable_answer=%r",
                row.cache_id,
                combinable_answer,
            )
            return "dry_run_generated", row.cache_id

        await update_combinable_answer(row.cache_id, combinable_answer)
        return "updated", row.cache_id


async def backfill_combinable_answers(
    *,
    limit: int,
    dry_run: bool = False,
    concurrency: int = 2,
    llm: LLMService | None = None,
) -> dict[str, int]:
    rows = await fetch_rows(limit)
    logger.info("⚠️ Found %s semantic cache rows to backfill", len(rows))
    if not rows:
        return {"empty": 1}

    llm = llm or LLMService()
    semaphore = asyncio.Semaphore(max(1, concurrency))
    tasks = [
        process_row(
            row,
            llm=llm,
            semaphore=semaphore,
            dry_run=dry_run,
        )
        for row in rows
    ]
    results = await asyncio.gather(*tasks)

    counts: dict[str, int] = {}
    for status, _cache_id in results:
        counts[status] = counts.get(status, 0) + 1
    logger.info("Backfill complete counts=%s", counts)
    return counts


async def run(limit: int, dry_run: bool, concurrency: int) -> None:
    await init_pool()
    pool = await get_pool()
    try:
        await backfill_combinable_answers(
            limit=limit,
            dry_run=dry_run,
            concurrency=concurrency,
        )
    finally:
        await pool.close()


def main() -> None:
    setup_logging(logging.INFO)
    parser = argparse.ArgumentParser(
        description="Backfill semantic_response_cache.combinable_answer using OpenAI."
    )
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--concurrency", type=int, default=2)
    args = parser.parse_args()

    asyncio.run(run(
        limit=max(1, args.limit),
        dry_run=args.dry_run,
        concurrency=max(1, args.concurrency),
    ))


if __name__ == "__main__":
    main()
