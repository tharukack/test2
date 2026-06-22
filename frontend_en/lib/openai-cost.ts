import type { DashboardOverview } from "@/lib/types";

export const MODEL_PRICING_OPTIONS = [
  { id: "gpt-4.1-mini", label: "GPT-4.1 mini", input: 0.4, cachedInput: 0.1, output: 1.6 },
  { id: "gpt-4.1", label: "GPT-4.1", input: 2, cachedInput: 0.5, output: 8 },
  { id: "gpt-4.1-nano", label: "GPT-4.1 nano", input: 0.1, cachedInput: 0.025, output: 0.4 },
  { id: "gpt-5.4-mini", label: "GPT-5.4 mini", input: 0.75, cachedInput: 0.075, output: 4.5 },
  { id: "gpt-5.4", label: "GPT-5.4", input: 2.5, cachedInput: 0.25, output: 15 },
  { id: "gpt-5.5", label: "GPT-5.5", input: 5, cachedInput: 0.5, output: 30 },
] as const;

export const WEB_SEARCH_PRICE_PER_1000_CALLS = 10;
export type PricingModelId = (typeof MODEL_PRICING_OPTIONS)[number]["id"];

export function getPricingModel(modelId: PricingModelId) {
  return MODEL_PRICING_OPTIONS.find((option) => option.id === modelId) ?? MODEL_PRICING_OPTIONS[0];
}

export function formatTokenCount(value: number) {
  const safeValue = Number.isFinite(value) ? value : 0;
  if (safeValue >= 1_000_000) {
    return `${(safeValue / 1_000_000).toFixed(3)}M`;
  }
  return new Intl.NumberFormat("en-US").format(safeValue);
}

export function formatUsd(value: number) {
  const safeValue = Number.isFinite(value) ? value : 0;
  const maximumFractionDigits = safeValue > 0 && safeValue < 0.01 ? 4 : safeValue < 1 ? 3 : 2;
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits,
  }).format(safeValue);
}

export function calculateOpenAiCost(kpis: DashboardOverview["kpis"], modelId: PricingModelId) {
  const pricingModel = getPricingModel(modelId);
  const uncachedInputTokens = Math.max(
    0,
    kpis.openAiUncachedPromptTokens || kpis.openAiPromptTokens - kpis.openAiCachedPromptTokens,
  );
  const uncachedInputCost = (uncachedInputTokens / 1_000_000) * pricingModel.input;
  const cachedInputCost = (kpis.openAiCachedPromptTokens / 1_000_000) * pricingModel.cachedInput;
  const outputCost = (kpis.openAiCompletionTokens / 1_000_000) * pricingModel.output;
  const webSearchCost = (kpis.webSearchTurns / 1_000) * WEB_SEARCH_PRICE_PER_1000_CALLS;
  const estimatedCost = uncachedInputCost + cachedInputCost + outputCost + webSearchCost;
  const cacheSavings =
    (kpis.openAiCachedPromptTokens / 1_000_000) *
    Math.max(0, pricingModel.input - pricingModel.cachedInput);

  return {
    pricingModel,
    uncachedInputTokens,
    uncachedInputCost,
    cachedInputCost,
    outputCost,
    webSearchCost,
    estimatedCost,
    cacheSavings,
  };
}
