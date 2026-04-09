import { beforeEach, describe, expect, it, vi } from "vitest";

const query = vi.fn();

vi.mock("@/lib/db", () => ({
  getDb: () => ({
    query,
  }),
}));

describe("getDashboardOverview", async () => {
  const { getDashboardOverview } = await import("@/lib/dashboard");

  beforeEach(() => {
    query.mockReset();
  });

  it("maps KPI, distributions, and trends from DB results", async () => {
    query
      .mockResolvedValueOnce({
        rows: [
          {
            active_users: 4,
            active_sessions: 7,
            total_chats: 12,
            avg_turn_processing_seconds: 8.4,
            web_search_rate: 27.5,
            total_messages: 42,
            kb_hit_rate: 61.2,
            small_talk_rate: 14.3,
          },
        ],
      })
      .mockResolvedValueOnce({
        rows: [{ label: "active", value: 7 }],
      })
      .mockResolvedValueOnce({
        rows: [{ label: "iOS", value: 3 }],
      })
      .mockResolvedValueOnce({
        rows: [{ label: "1.0.0", value: 2 }],
      })
      .mockResolvedValueOnce({
        rows: [
          { day: "2026-04-01", value: 3 },
          { day: "2026-04-02", value: 5 },
        ],
      })
      .mockResolvedValueOnce({
        rows: [
          { day: "2026-04-01", value: 8 },
          { day: "2026-04-02", value: 11 },
        ],
      })
      .mockResolvedValueOnce({
        rows: [
          { day: "2026-04-01", value: 4 },
          { day: "2026-04-02", value: 6 },
        ],
      });

    const result = await getDashboardOverview({
      from: "2026-04-01",
      to: "2026-04-07",
      patientId: "",
      sessionId: "",
      deviceId: "",
      status: "",
      isSmallTalk: "",
      needsWebSearch: "",
      syncedWithHb: "",
      intent: "",
      category: "",
      subcategory: "",
      page: 1,
      pageSize: 25,
      sortBy: "started_at",
      sortDir: "desc",
    });

    expect(result.kpis.activeUsers).toBe(4);
    expect(result.kpis.activeSessions).toBe(7);
    expect(result.kpis.totalChats).toBe(12);
    expect(result.kpis.avgTurnProcessingSeconds).toBe(8.4);
    expect(result.kpis.webSearchRate).toBe(27.5);
    expect(result.kpis.totalMessages).toBe(42);
    expect(result.kpis.kbHitRate).toBe(61.2);
    expect(result.kpis.smallTalkRate).toBe(14.3);
    expect(result.trends.chats).toEqual([
      { day: "2026-04-01", value: 3 },
      { day: "2026-04-02", value: 5 },
    ]);
    expect(result.distributions.os).toEqual([{ label: "iOS", value: 3 }]);
    expect(result.distributions.appVersions).toEqual([{ label: "1.0.0", value: 2 }]);
    expect(query).toHaveBeenCalledTimes(7);
  });
});
