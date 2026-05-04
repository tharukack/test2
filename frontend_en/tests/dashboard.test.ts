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

describe("endConversationSessionManually", async () => {
  const { endConversationSessionManually } = await import("@/lib/dashboard");

  beforeEach(() => {
    query.mockReset();
  });

  it("marks an eligible session as ended", async () => {
    const sessionId = "11111111-1111-4111-8111-111111111111";
    query.mockResolvedValueOnce({
      rows: [
        {
          session_id: sessionId,
          patient_id: "patient-1",
          user_display_name: null,
          device_id: null,
          started_at: "2026-04-01T00:00:00.000Z",
          ended_at: "2026-04-03T00:00:00.000Z",
          status: "ended",
          can_end_manually: false,
          duration_seconds: 172800,
          turn_count: 0,
          message_count: 0,
          last_message_at: null,
          small_talk_turns: 0,
          web_search_turns: 0,
        },
      ],
    });

    const result = await endConversationSessionManually(sessionId);

    expect(result.status).toBe("ended");
    if (result.status === "ended") {
      expect(result.session.status).toBe("ended");
      expect(result.session.canEndManually).toBe(false);
    }
    expect(query).toHaveBeenCalledTimes(1);
    expect(query.mock.calls[0][0]).toContain("UPDATE conversation_sessions");
  });

  it("returns too_new when the session is not 48 hours old", async () => {
    const sessionId = "11111111-1111-4111-8111-111111111111";
    query
      .mockResolvedValueOnce({ rows: [] })
      .mockResolvedValueOnce({
        rows: [
          {
            session_id: sessionId,
            started_at: "2026-05-04T00:00:00.000Z",
            ended_at: null,
          },
        ],
      });

    await expect(endConversationSessionManually(sessionId)).resolves.toEqual({ status: "too_new" });
    expect(query).toHaveBeenCalledTimes(2);
  });
});
