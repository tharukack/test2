import { describe, expect, it } from "vitest";

import { calculateOpenAiCost } from "@/lib/openai-cost";
import type { DashboardOverview } from "@/lib/types";

function billingKpis(
  overrides: Partial<DashboardOverview["kpis"]> = {},
): DashboardOverview["kpis"] {
  return {
    openAiPromptTokens: 0,
    openAiCompletionTokens: 0,
    openAiTotalTokens: 0,
    openAiCachedPromptTokens: 0,
    openAiUncachedPromptTokens: 0,
    webSearchTurns: 0,
    longTermMemoryInputTokens: null,
    longTermMemoryCachedInputTokens: null,
    longTermMemoryOutputTokens: null,
    longTermMemoryTotalTokens: null,
    ...overrides,
  } as DashboardOverview["kpis"];
}

describe("calculateOpenAiCost", () => {
  it("prices Realtime Mini text input, cached input, and output separately", () => {
    const estimate = calculateOpenAiCost(
      billingKpis({
        openAiPromptTokens: 1_000_000,
        openAiCachedPromptTokens: 250_000,
        openAiCompletionTokens: 100_000,
      }),
      "gpt-realtime-2.1-mini",
    );

    expect(estimate.uncachedInputCost).toBeCloseTo(0.45);
    expect(estimate.cachedInputCost).toBeCloseTo(0.015);
    expect(estimate.outputCost).toBeCloseTo(0.24);
    expect(estimate.estimatedCost).toBeCloseTo(0.705);
  });

  it("adds long-term-memory usage using the selected model pricing", () => {
    const estimate = calculateOpenAiCost(
      billingKpis({
        longTermMemoryInputTokens: 1_000_000,
        longTermMemoryCachedInputTokens: 250_000,
        longTermMemoryOutputTokens: 500_000,
        longTermMemoryTotalTokens: 1_500_000,
      }),
      "gpt-4.1",
    );

    expect(estimate.pricingModel.id).toBe("gpt-4.1");
    expect(estimate.longTermMemoryUncachedInputTokens).toBe(750_000);
    expect(estimate.longTermMemoryUncachedInputCost).toBeCloseTo(1.5);
    expect(estimate.longTermMemoryCachedInputCost).toBeCloseTo(0.125);
    expect(estimate.longTermMemoryOutputCost).toBeCloseTo(4);
    expect(estimate.longTermMemoryCost).toBeCloseTo(5.625);
    expect(estimate.estimatedCost).toBeCloseTo(5.625);
  });

  it("does not invent a memory charge when Prometheus metrics are unavailable", () => {
    const estimate = calculateOpenAiCost(billingKpis(), "gpt-4.1-mini");

    expect(estimate.longTermMemoryMetricsAvailable).toBe(false);
    expect(estimate.longTermMemoryCost).toBe(0);
    expect(estimate.estimatedCost).toBe(0);
  });
});
