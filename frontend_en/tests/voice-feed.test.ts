import { beforeEach, describe, expect, it, vi } from "vitest";

import { buildVoiceFeedCopyText } from "@/lib/voice-feed-format";
import { VoiceFeedEntry } from "@/lib/types";


const query = vi.fn();

vi.mock("@/lib/db", () => ({
  getDb: () => ({
    query,
  }),
}));


describe("voice feed data", async () => {
  const { getVoiceFeedEntries, getVoiceFeedSummaries } = await import("@/lib/voice-feed");

  beforeEach(() => {
    query.mockReset();
  });

  it("maps feed summaries ordered by the database query", async () => {
    query.mockResolvedValueOnce({
      rows: [
        {
          voice_feed_id: "feed-2",
          entry_count: 3,
          last_received_at: "2026-07-28T04:00:00.000Z",
        },
      ],
    });

    await expect(getVoiceFeedSummaries()).resolves.toEqual([
      {
        voiceFeedId: "feed-2",
        entryCount: 3,
        lastReceivedAt: "2026-07-28T04:00:00.000Z",
      },
    ]);
    expect(query.mock.calls[0][0]).toContain("ORDER BY last_received_at DESC");
  });

  it("loads only the selected voice feed", async () => {
    query.mockResolvedValueOnce({
      rows: [
        {
          entry_id: "entry-1",
          voice_feed_id: "feed-1",
          request_id: "line-1",
          transcription: "Hello",
          client_timestamp_ms: "1785196800000",
          received_at: "2026-07-28T03:00:00.000Z",
          transcribed_at: "2026-07-28T03:00:01.000Z",
        },
      ],
    });

    const result = await getVoiceFeedEntries("feed-1");

    expect(query.mock.calls[0][1]).toEqual(["feed-1"]);
    expect(result[0]).toEqual({
      entryId: "entry-1",
      voiceFeedId: "feed-1",
      requestId: "line-1",
      transcription: "Hello",
      clientTimestampMs: 1785196800000,
      receivedAt: "2026-07-28T03:00:00.000Z",
      transcribedAt: "2026-07-28T03:00:01.000Z",
    });
  });
});


describe("voice feed copy formatting", () => {
  it("copies transcription lines in chronological order", () => {
    const entries: VoiceFeedEntry[] = [
      {
        entryId: "entry-2",
        voiceFeedId: "feed-1",
        requestId: "line-2",
        transcription: "Second line",
        clientTimestampMs: null,
        receivedAt: "2026-07-28T03:01:00.000Z",
        transcribedAt: "2026-07-28T03:01:01.000Z",
      },
      {
        entryId: "entry-1",
        voiceFeedId: "feed-1",
        requestId: "line-1",
        transcription: "First line",
        clientTimestampMs: null,
        receivedAt: "2026-07-28T03:00:00.000Z",
        transcribedAt: "2026-07-28T03:00:01.000Z",
      },
    ];

    expect(buildVoiceFeedCopyText(entries)).toBe("First line\nSecond line");
  });
});

