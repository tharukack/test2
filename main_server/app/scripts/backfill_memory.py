from __future__ import annotations

import argparse
import asyncio
import uuid
from datetime import datetime, timezone

from app.db.pool import get_pool, init_pool
from app.services.memory_service import (
    calculate_retention_until,
    enqueue_completed_turn_conn,
    sync_patient_memory_state_conn,
)


async def backfill_memory(*, dry_run: bool = True, limit: int | None = None) -> dict[str, int]:
    pool = await get_pool()
    counts = {"eligible": 0, "queued": 0, "already_queued_or_skipped": 0}
    async with pool.acquire() as conn:
        users = await conn.fetch("SELECT patient_id, enrollment_end_date FROM user_data")
        tombstones = {
            row["patient_id"]
            for row in await conn.fetch(
                """
                SELECT patient_id FROM memory_patient_state
                WHERE status IN ('deletion_pending','deleted')
                """
            )
        }
        eligible_patient_ids = [
            user["patient_id"]
            for user in users
            if user["patient_id"] not in tombstones
            and (retention_until := calculate_retention_until(user["enrollment_end_date"]))
            and retention_until > datetime.now(timezone.utc)
        ]
        if not dry_run:
            async with conn.transaction():
                for user in users:
                    await sync_patient_memory_state_conn(
                        conn,
                        patient_id=user["patient_id"],
                        enrollment_end_date=user["enrollment_end_date"],
                    )

        sql = """
            SELECT t.turn_id
            FROM conversation_turns t
            JOIN user_data u ON u.patient_id=t.patient_id
            LEFT JOIN memory_outbox o ON o.turn_id=t.turn_id
            WHERE t.status='completed'
              AND t.patient_id = ANY($1::text[])
              AND BTRIM(t.raw_query) <> ''
              AND BTRIM(COALESCE(t.final_response_text,'')) <> ''
              AND o.turn_id IS NULL
            ORDER BY t.created_at ASC, t.turn_id ASC
        """
        args = [eligible_patient_ids]
        if limit is not None:
            sql += " LIMIT $2"
            args.append(limit)
        rows = await conn.fetch(sql, *args)
        counts["eligible"] = len(rows)
        if dry_run:
            return counts

        for row in rows:
            async with conn.transaction():
                queued = await enqueue_completed_turn_conn(
                    conn,
                    uuid.UUID(str(row["turn_id"])),
                    is_backfill=True,
                )
            if queued:
                counts["queued"] += 1
            else:
                counts["already_queued_or_skipped"] += 1
    return counts


async def _main() -> None:
    parser = argparse.ArgumentParser(description="Idempotently queue eligible Bugsy turns for Hindsight")
    parser.add_argument("--apply", action="store_true", help="Queue rows; default is dry-run")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    await init_pool()
    print(await backfill_memory(dry_run=not args.apply, limit=args.limit))


if __name__ == "__main__":
    asyncio.run(_main())
