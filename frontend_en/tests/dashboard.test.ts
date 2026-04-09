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

  it("maps KPI values and trend rows from DB results", async () => {
    query
      .mockResolvedValueOnce({
        rows: [
          {
            active_users: 4,
            active_sessions: 7,
            total_chats: 12,
            avg_turn_processing_seconds: 8.4,
            web_search_rate: 27.5,
          },
        ],
      })
      .mockResolvedValueOnce({
        rows: [
          { day: "2026-04-01", value: 3 },
          { day: "2026-04-02", value: 5 },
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
    expect(result.trends.chats).toEqual([
      { day: "2026-04-01", value: 3 },
      { day: "2026-04-02", value: 5 },
    ]);
    expect(query).toHaveBeenCalledTimes(2);
  });
});
