import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const query = vi.fn();

afterEach(() => {
  vi.unstubAllEnvs();
});

vi.mock("@/lib/db", () => ({
  getDb: () => ({
    query,
  }),
}));

describe("getDashboardOverview", async () => {
  const { getDashboardOverview } = await import("@/lib/dashboard");

  beforeEach(() => {
    query.mockReset();
    vi.stubEnv("PROMETHEUS_URL", "");
  });

  it("maps KPI, distributions, and trends from DB results", async () => {
    query
      .mockResolvedValueOnce({
        rows: [
          {
            active_users: 4,
            active_sessions: 7,
            total_chats: 12,
            total_turns: 18,
            avg_turn_processing_seconds: 8.4,
            web_search_rate: 27.5,
            web_search_turns: 5,
            clean_response_hit_rate: 72.3,
            clean_response_turns: 13,
            clean_retry_rate: 5.6,
            clean_retry_turns: 1,
            clean_repaired_rate: 11.1,
            clean_repaired_turns: 2,
            clean_reask_rate: 16.7,
            clean_reask_turns: 3,
            final_llm_hit_rate: 44.4,
            final_llm_turns: 8,
            agreement_hit_rate: 11.1,
            agreement_turns: 2,
            total_messages: 42,
            kb_hit_rate: 61.2,
            small_talk_rate: 14.3,
            cache_hit_rate: 27.7,
            cache_hit_turns: 5,
            semantic_cache_rate: 22.2,
            small_talk_cache_rate: 5.5,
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
        rows: [{ label: "semantic_cache_single", value: 6 }],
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
      timeRange: "all",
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
      responseSource: "",
      page: 1,
      pageSize: 25,
      sortBy: "started_at",
      sortDir: "desc",
    });

    expect(result.kpis.activeUsers).toBe(4);
    expect(result.kpis.activeSessions).toBe(7);
    expect(result.kpis.totalChats).toBe(12);
    expect(result.kpis.totalTurns).toBe(18);
    expect(result.kpis.avgTurnProcessingSeconds).toBe(8.4);
    expect(result.kpis.webSearchRate).toBe(27.5);
    expect(result.kpis.webSearchTurns).toBe(5);
    expect(result.kpis.cleanResponseHitRate).toBe(72.3);
    expect(result.kpis.cleanResponseTurns).toBe(13);
    expect(result.kpis.cleanRetryRate).toBe(5.6);
    expect(result.kpis.cleanRetryTurns).toBe(1);
    expect(result.kpis.cleanRepairedRate).toBe(11.1);
    expect(result.kpis.cleanRepairedTurns).toBe(2);
    expect(result.kpis.cleanReaskRate).toBe(16.7);
    expect(result.kpis.cleanReaskTurns).toBe(3);
    expect(result.kpis.finalLlmHitRate).toBe(44.4);
    expect(result.kpis.finalLlmTurns).toBe(8);
    expect(result.kpis.agreementHitRate).toBe(11.1);
    expect(result.kpis.agreementTurns).toBe(2);
    expect(result.kpis.totalMessages).toBe(42);
    expect(result.kpis.kbHitRate).toBe(61.2);
    expect(result.kpis.smallTalkRate).toBe(14.3);
    expect(result.kpis.cacheHitRate).toBe(27.7);
    expect(result.kpis.cacheHitTurns).toBe(5);
    expect(result.kpis.semanticCacheRate).toBe(22.2);
    expect(result.kpis.smallTalkCacheRate).toBe(5.5);
    expect(result.kpis.longTermMemoryTotalTokens).toBeNull();
    expect(result.kpis.longTermMemoryCachedInputTokens).toBeNull();
    expect(result.trends.chats).toEqual([
      { day: "2026-04-01", value: 3 },
      { day: "2026-04-02", value: 5 },
    ]);
    expect(result.distributions.os).toEqual([{ label: "iOS", value: 3 }]);
    expect(result.distributions.appVersions).toEqual([{ label: "1.0.0", value: 2 }]);
    expect(result.distributions.responseSources).toEqual([{ label: "semantic_cache_single", value: 6 }]);
    expect(query).toHaveBeenCalledTimes(8);
  });
});

describe("getConversationDetail", async () => {
  const { getConversationDetail } = await import("@/lib/dashboard");

  beforeEach(() => {
    query.mockReset();
  });

  it("maps response source and cache metadata from turn rows", async () => {
    const sessionId = "11111111-1111-4111-8111-111111111111";
    const turnId = "22222222-2222-4222-8222-222222222222";

    query
      .mockResolvedValueOnce({
        rows: [
          {
            session_id: sessionId,
            patient_id: "patient-1",
            user_display_name: "Patient One",
            device_id: "device-1",
            started_at: "2026-04-01T00:00:00.000Z",
            ended_at: null,
            status: "active",
            can_end_manually: false,
            duration_seconds: 60,
            turn_count: 1,
            message_count: 1,
            last_message_at: "2026-04-01T00:00:03.000Z",
            small_talk_turns: 0,
            web_search_turns: 0,
            semantic_cache_turns: 1,
            small_talk_cache_turns: 0,
          },
        ],
      })
      .mockResolvedValueOnce({
        rows: [
          {
            message_id: "33333333-3333-4333-8333-333333333333",
            turn_id: turnId,
            patient_id: "patient-1",
            role: "assistant",
            text: "Cached answer",
            synced_with_hb: false,
            created_at: "2026-04-01T00:00:03.000Z",
          },
        ],
      })
      .mockResolvedValueOnce({
        rows: [
          {
            turn_id: turnId,
            request_id: "request-1",
            patient_id: "patient-1",
            raw_query: "Can I shower?",
            cleaned_queries: ["Can I shower?"],
            normalized_queries: ["Can I shower with HeartBug?"],
            classification: [{ intent: "QUESTION_INTENT", category: "COMPANY_KB_Q", subcategory: "GENERAL", confidence: 0.95 }],
            is_small_talk: false,
            needs_web_search: false,
            kb_item_ids: ["kb_1"],
            calming_response: null,
            small_talk_response: null,
            final_response_text: "Cached answer",
            response_source: "semantic_cache_single",
            semantic_cache_hit: true,
            semantic_cache_score: 0.98,
            semantic_cache_mode: "single",
            semantic_cache_ids: ["cache-1"],
            semantic_cache_combiner_model: null,
            small_talk_cache_hit: false,
            small_talk_cache_score: null,
            status: "completed",
            created_at: "2026-04-01T00:00:00.000Z",
            updated_at: "2026-04-01T00:00:02.000Z",
            completed_at: "2026-04-01T00:00:03.000Z",
            duration_seconds: 3,
          },
        ],
      });

    const result = await getConversationDetail(sessionId);

    expect(result?.turns[0].responseSource).toBe("semantic_cache_single");
    expect(result?.turns[0].semanticCacheHit).toBe(true);
    expect(result?.turns[0].semanticCacheScore).toBe(0.98);
    expect(result?.turns[0].semanticCacheIds).toEqual(["cache-1"]);
    expect(result?.insights.semanticCacheRate).toBe(100);
    expect(result?.insights.responseSourceCounts).toEqual([{ label: "semantic_cache_single", value: 1 }]);
  });
});

describe("getConversationDetails", async () => {
  const { getConversationDetails } = await import("@/lib/dashboard");

  beforeEach(() => {
    query.mockReset();
  });

  it("loads details for multiple sessions in the requested order", async () => {
    const sessionOne = "11111111-1111-4111-8111-111111111111";
    const sessionTwo = "22222222-2222-4222-8222-222222222222";

    query
      .mockResolvedValueOnce({
        rows: [
          {
            session_id: sessionTwo,
            patient_id: "patient-2",
            user_display_name: "Patient Two",
            device_id: "device-2",
            started_at: "2026-04-02T00:00:00.000Z",
            ended_at: null,
            status: "active",
            can_end_manually: false,
            duration_seconds: 90,
            turn_count: 1,
            message_count: 0,
            last_message_at: null,
            small_talk_turns: 0,
            web_search_turns: 0,
            semantic_cache_turns: 0,
            small_talk_cache_turns: 0,
          },
          {
            session_id: sessionOne,
            patient_id: "patient-1",
            user_display_name: "Patient One",
            device_id: "device-1",
            started_at: "2026-04-01T00:00:00.000Z",
            ended_at: null,
            status: "active",
            can_end_manually: false,
            duration_seconds: 60,
            turn_count: 1,
            message_count: 1,
            last_message_at: "2026-04-01T00:00:03.000Z",
            small_talk_turns: 0,
            web_search_turns: 0,
            semantic_cache_turns: 1,
            small_talk_cache_turns: 0,
          },
        ],
      })
      .mockResolvedValueOnce({
        rows: [
          {
            session_id: sessionOne,
            message_id: "33333333-3333-4333-8333-333333333333",
            turn_id: "44444444-4444-4444-8444-444444444444",
            patient_id: "patient-1",
            role: "assistant",
            text: "Cached answer",
            synced_with_hb: false,
            created_at: "2026-04-01T00:00:03.000Z",
          },
        ],
      })
      .mockResolvedValueOnce({
        rows: [
          {
            session_id: sessionTwo,
            turn_id: "55555555-5555-4555-8555-555555555555",
            request_id: "request-2",
            patient_id: "patient-2",
            raw_query: "Are you there?",
            cleaned_queries: null,
            normalized_queries: null,
            classification: null,
            is_small_talk: false,
            needs_web_search: false,
            kb_item_ids: null,
            calming_response: null,
            small_talk_response: null,
            final_response_text: "Yes, I'm here.",
            response_source: "mobile",
            semantic_cache_hit: false,
            semantic_cache_score: null,
            semantic_cache_mode: null,
            semantic_cache_ids: null,
            semantic_cache_combiner_model: null,
            small_talk_cache_hit: false,
            small_talk_cache_score: null,
            status: "completed",
            created_at: "2026-04-02T00:00:00.000Z",
            updated_at: "2026-04-02T00:00:01.000Z",
            completed_at: "2026-04-02T00:00:02.000Z",
            duration_seconds: 2,
          },
        ],
      });

    const result = await getConversationDetails([sessionOne, sessionTwo]);

    expect(result.map((item) => item.session.sessionId)).toEqual([sessionOne, sessionTwo]);
    expect(result[0].messages[0].text).toBe("Cached answer");
    expect(result[1].turns[0].responseSource).toBe("mobile");
    expect(query).toHaveBeenCalledTimes(3);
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
          semantic_cache_turns: 0,
          small_talk_cache_turns: 0,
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
