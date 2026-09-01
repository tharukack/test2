from __future__ import annotations

import asyncio
import logging
import os
import socket
from contextlib import AsyncExitStack
from typing import Any

from prometheus_client import Counter, Gauge, start_http_server

from app.core.config import Config
from app.core.logging_config import setup_logging
from app.db.pool import get_pool, init_pool
from app.services.memory_service import (
    confirm_patient_deleted,
    mark_expired_patients_for_deletion,
    memory_service,
    pending_patient_deletions,
)


setup_logging()
logger = logging.getLogger(__name__)
config = Config()
OUTBOX_BACKLOG = Gauge("bugsy_memory_outbox_backlog", "Pending memory outbox rows")
OUTBOX_OLDEST_AGE = Gauge("bugsy_memory_outbox_oldest_age_seconds", "Age of oldest pending memory row")
RETAIN_SUBMISSIONS = Counter("bugsy_memory_retain_submissions_total", "Memory retain submissions", ("status",))
PURGE_FAILURES = Counter("bugsy_memory_retention_purge_failures_total", "Physical bank purge failures")


class MemoryDispatcher:
    def __init__(self):
        self.worker_id = f"{socket.gethostname()}-{os.getpid()}"
        self._semaphore = asyncio.Semaphore(config.MEMORY_DISPATCH_MAX_CONCURRENT)
        self._backfill_semaphore = asyncio.Semaphore(2)

    async def start(self) -> None:
        await init_pool()
        start_http_server(config.MEMORY_METRICS_PORT)
        logger.info("Memory dispatcher started worker_id=%s", self.worker_id)
        await asyncio.gather(self._dispatch_loop(), self._retention_loop())

    async def _dispatch_loop(self) -> None:
        while True:
            try:
                rows = await self._claim_batch()
                await self._update_backlog_metrics()
                if not rows:
                    await self._process_turn_deletions()
                    await asyncio.sleep(config.MEMORY_DISPATCH_POLL_S)
                    continue
                await asyncio.gather(*(self._submit(row) for row in rows))
                await self._process_turn_deletions()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Memory dispatch loop failed")
                await asyncio.sleep(min(config.MEMORY_DISPATCH_POLL_S * 5, 10))

    async def _claim_batch(self) -> list[dict[str, Any]]:
        if not config.MEMORY_RETAIN_ENABLED:
            return []
        pool = await get_pool()
        async with pool.acquire() as conn:
            async with conn.transaction():
                rows = await conn.fetch(
                    """
                    WITH candidates AS (
                        SELECT o.outbox_id
                        FROM memory_outbox o
                        JOIN memory_patient_state s ON s.patient_id=o.patient_id
                        WHERE (
                            o.status IN ('pending','failed')
                            OR (o.status='submitting' AND o.updated_at < NOW()-INTERVAL '5 minutes')
                          )
                          AND o.next_attempt_at <= NOW()
                          AND o.retry_count < $1
                          AND s.status='active'
                          AND s.retention_until > NOW()
                        ORDER BY o.created_at
                        FOR UPDATE OF o SKIP LOCKED
                        LIMIT $2
                    )
                    UPDATE memory_outbox o
                    SET status='submitting', updated_at=NOW()
                    FROM candidates c
                    WHERE o.outbox_id=c.outbox_id
                    RETURNING o.*
                    """,
                    config.MEMORY_MAX_RETRIES,
                    config.MEMORY_DISPATCH_BATCH_SIZE,
                )
        return [dict(row) for row in rows]

    async def _load_turn(self, outbox_id) -> dict[str, Any] | None:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT o.*, t.raw_query, t.final_response_text, t.request_id, t.session_id,
                       t.response_source, t.created_at
                FROM memory_outbox o
                JOIN conversation_turns t ON t.turn_id=o.turn_id
                JOIN memory_patient_state s ON s.patient_id=o.patient_id
                WHERE o.outbox_id=$1 AND o.status='submitting'
                  AND s.status='active' AND s.retention_until > NOW()
                """,
                outbox_id,
            )
        return dict(row) if row else None

    async def _submit(self, claimed: dict[str, Any]) -> None:
        async with AsyncExitStack() as stack:
            await stack.enter_async_context(self._semaphore)
            if claimed.get("is_backfill"):
                await stack.enter_async_context(self._backfill_semaphore)
            row = await self._load_turn(claimed["outbox_id"])
            if row is None:
                await self._cancel(claimed["outbox_id"])
                return
            try:
                if not await self._bank_initialized(row["patient_id"]):
                    await memory_service.ensure_bank(row["bank_id"])
                    await self._mark_bank_initialized(row["patient_id"])
                await memory_service.retain_turn(row)
                await self._mark_submitted(row["outbox_id"])
                RETAIN_SUBMISSIONS.labels(status="submitted").inc()
            except Exception as exc:
                logger.exception(
                    "Memory retain submission failed outbox_id=%s retry=%s",
                    row["outbox_id"],
                    row["retry_count"],
                )
                await self._mark_failed(row["outbox_id"], row["retry_count"], exc)
                RETAIN_SUBMISSIONS.labels(status="failed").inc()

    async def _update_backlog_metrics(self) -> None:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT COUNT(*) AS backlog,
                       COALESCE(EXTRACT(EPOCH FROM (NOW()-MIN(created_at))),0) AS oldest_age
                FROM memory_outbox WHERE status IN ('pending','failed','submitting','delete_pending')
                """
            )
        OUTBOX_BACKLOG.set(float(row["backlog"] or 0))
        OUTBOX_OLDEST_AGE.set(float(row["oldest_age"] or 0))

    async def _bank_initialized(self, patient_id: str) -> bool:
        pool = await get_pool()
        async with pool.acquire() as conn:
            return bool(await conn.fetchval(
                "SELECT bank_initialized FROM memory_patient_state WHERE patient_id=$1",
                patient_id,
            ))

    async def _mark_bank_initialized(self, patient_id: str) -> None:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE memory_patient_state SET bank_initialized=TRUE, updated_at=NOW() WHERE patient_id=$1 AND status='active'",
                patient_id,
            )

    async def _mark_submitted(self, outbox_id) -> None:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE memory_outbox SET status='submitted', submitted_at=NOW(), last_error=NULL,
                    updated_at=NOW() WHERE outbox_id=$1 AND status='submitting'
                """,
                outbox_id,
            )

    async def _mark_failed(self, outbox_id, retry_count: int, exc: Exception) -> None:
        next_retry = retry_count + 1
        delay_seconds = min(2 ** min(next_retry, 10), 3600)
        status = "failed" if next_retry < config.MEMORY_MAX_RETRIES else "cancelled"
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE memory_outbox SET status=$2, retry_count=$3,
                    next_attempt_at=NOW()+($4 * INTERVAL '1 second'), last_error=$5, updated_at=NOW()
                WHERE outbox_id=$1 AND status='submitting'
                """,
                outbox_id,
                status,
                next_retry,
                delay_seconds,
                repr(exc)[:2000],
            )

    async def _cancel(self, outbox_id) -> None:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE memory_outbox SET status='cancelled', updated_at=NOW() WHERE outbox_id=$1",
                outbox_id,
            )

    async def _process_turn_deletions(self) -> None:
        pool = await get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT outbox_id, bank_id, document_id, operation_id, retry_count
                FROM memory_outbox
                WHERE status='delete_pending' AND next_attempt_at <= NOW()
                ORDER BY deletion_requested_at
                LIMIT $1
                """,
                config.MEMORY_DISPATCH_BATCH_SIZE,
            )
        for raw in rows:
            row = dict(raw)
            try:
                try:
                    await memory_service.cancel_operation(
                        row["bank_id"], str(row["operation_id"])
                    )
                except Exception:
                    # A completed or unknown operation is safe to follow with document deletion.
                    pass
                await memory_service.delete_document(row["bank_id"], row["document_id"])
                await self._cancel(row["outbox_id"])
            except Exception as exc:
                await self._retry_turn_deletion(row, exc)

    async def _retry_turn_deletion(self, row: dict[str, Any], exc: Exception) -> None:
        retry_count = int(row["retry_count"] or 0) + 1
        delay_seconds = min(2 ** min(retry_count, 10), 3600)
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE memory_outbox SET retry_count=$2, next_attempt_at=NOW()+($3*INTERVAL '1 second'),
                    last_error=$4, updated_at=NOW() WHERE outbox_id=$1 AND status='delete_pending'
                """,
                row["outbox_id"], retry_count, delay_seconds, repr(exc)[:2000],
            )

    async def _retention_loop(self) -> None:
        while True:
            try:
                expired = await mark_expired_patients_for_deletion()
                if expired:
                    logger.info("Memory retention expired patients=%s", expired)
                await self._purge_pending_patients()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Memory retention cleanup failed")
            await asyncio.sleep(config.MEMORY_PURGE_INTERVAL_S)

    async def _purge_pending_patients(self) -> None:
        for row in await pending_patient_deletions():
            try:
                pool = await get_pool()
                async with pool.acquire() as conn:
                    operations = await conn.fetch(
                        "SELECT operation_id FROM memory_outbox WHERE patient_id=$1",
                        row["patient_id"],
                    )
                for operation in operations:
                    try:
                        await memory_service.cancel_operation(
                            row["bank_id"], str(operation["operation_id"])
                        )
                    except Exception:
                        pass
                await memory_service.delete_bank(row["bank_id"])
                await confirm_patient_deleted(row["patient_id"])
            except Exception as exc:
                logger.exception("Physical memory bank deletion failed")
                PURGE_FAILURES.inc()
                await confirm_patient_deleted(row["patient_id"], repr(exc))


async def main() -> None:
    await MemoryDispatcher().start()


if __name__ == "__main__":
    asyncio.run(main())
