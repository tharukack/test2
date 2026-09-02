import { afterEach, describe, expect, it, vi } from "vitest";

import { getHindsightTokenUsage } from "@/lib/hindsight-metrics";
import type { DashboardFilters } from "@/lib/types";

const filters: DashboardFilters = {
  from: "2026-08-01",
  to: "2026-08-31",
  timeRange: "last_hour",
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
};

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("getHindsightTokenUsage", () => {
  it("sums Hindsight retain extraction input, cached input, and output counters", async () => {
    vi.stubEnv("PROMETHEUS_URL", "http://prometheus:9090");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ data: { result: [{ value: [1, "1200"] }] } }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ data: { result: [{ value: [1, "400"] }] } }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ data: { result: [{ value: [1, "300"] }] } }),
      });
    vi.stubGlobal("fetch", fetchMock);

    await expect(getHindsightTokenUsage(filters)).resolves.toEqual({
      inputTokens: 1200,
      cachedInputTokens: 400,
      outputTokens: 300,
      totalTokens: 1500,
    });

    const queries = fetchMock.mock.calls.map(([url]) => new URL(String(url)).searchParams.get("query"));
    expect(queries[0]).toContain("hindsight_llm_tokens_input_tokens_total");
    expect(queries[1]).toContain("hindsight_llm_tokens_cached_input_tokens_total");
    expect(queries[2]).toContain("hindsight_llm_tokens_output_tokens_total");
    expect(queries[0]).toContain('scope="retain_extract_facts"');
    expect(queries[0]).toContain("[3600s]");
  });

  it("fails open when Prometheus is unavailable", async () => {
    vi.stubEnv("PROMETHEUS_URL", "http://prometheus:9090");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
    await expect(getHindsightTokenUsage(filters)).resolves.toBeNull();
  });
});
