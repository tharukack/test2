from datetime import datetime
import uuid

from app.db.pool import get_pool


class VoiceFeedService:
    async def upsert_entry(
        self,
        *,
        voice_feed_id: str,
        request_id: str,
        transcription: str,
        client_timestamp_ms: int | None,
        received_at: datetime,
    ) -> uuid.UUID:
        pool = await get_pool()
        entry_id = uuid.uuid4()

        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO voice_feed_entries(
                    entry_id,
                    voice_feed_id,
                    request_id,
                    transcription,
                    client_timestamp_ms,
                    received_at,
                    transcribed_at
                )
                VALUES ($1, $2, $3, $4, $5, $6, NOW())
                ON CONFLICT (voice_feed_id, request_id)
                DO UPDATE SET
                    transcription = EXCLUDED.transcription,
                    transcribed_at = NOW()
                RETURNING entry_id
                """,
                entry_id,
                voice_feed_id,
                request_id,
                transcription,
                client_timestamp_ms,
                received_at,
            )

        return row["entry_id"]
