import { getDb } from "@/lib/db";
import { VoiceFeedEntry, VoiceFeedSummary } from "@/lib/types";


export async function getVoiceFeedSummaries(): Promise<VoiceFeedSummary[]> {
  const result = await getDb().query(`
    SELECT
      voice_feed_id,
      COUNT(*)::int AS entry_count,
      MAX(received_at) AS last_received_at
    FROM voice_feed_entries
    GROUP BY voice_feed_id
    ORDER BY last_received_at DESC, voice_feed_id ASC
  `);

  return result.rows.map((row) => ({
    voiceFeedId: String(row.voice_feed_id),
    entryCount: Number(row.entry_count),
    lastReceivedAt: String(row.last_received_at),
  }));
}


export async function getVoiceFeedEntries(voiceFeedId: string): Promise<VoiceFeedEntry[]> {
  if (!voiceFeedId) {
    return [];
  }

  const result = await getDb().query(
    `
      SELECT
        entry_id,
        voice_feed_id,
        request_id,
        transcription,
        client_timestamp_ms,
        received_at,
        transcribed_at
      FROM voice_feed_entries
      WHERE voice_feed_id = $1
      ORDER BY received_at DESC, entry_id DESC
    `,
    [voiceFeedId],
  );

  return result.rows.map((row) => ({
    entryId: String(row.entry_id),
    voiceFeedId: String(row.voice_feed_id),
    requestId: String(row.request_id),
    transcription: String(row.transcription),
    clientTimestampMs:
      row.client_timestamp_ms === null || row.client_timestamp_ms === undefined
        ? null
        : Number(row.client_timestamp_ms),
    receivedAt: String(row.received_at),
    transcribedAt: String(row.transcribed_at),
  }));
}

