import { DashboardFilters } from "@/lib/types";

type PrometheusResponse = {
  status?: string;
  data?: {
    result?: Array<{ value?: [number, string] }>;
  };
};

export type HindsightTokenUsage = {
  inputTokens: number;
  cachedInputTokens: number;
  outputTokens: number;
  totalTokens: number;
};

const RELATIVE_SECONDS: Partial<Record<DashboardFilters["timeRange"], number>> = {
  last_hour: 60 * 60,
  last_3_hours: 3 * 60 * 60,
  last_6_hours: 6 * 60 * 60,
  last_12_hours: 12 * 60 * 60,
  last_day: 24 * 60 * 60,
  last_3_days: 3 * 24 * 60 * 60,
  last_week: 7 * 24 * 60 * 60,
  last_two_weeks: 14 * 24 * 60 * 60,
  last_month: 31 * 24 * 60 * 60,
  last_three_months: 92 * 24 * 60 * 60,
  last_year: 365 * 24 * 60 * 60,
};

function metricWindow(filters: DashboardFilters, nowMs = Date.now()) {
  const configuredMax = Number.parseInt(
    process.env.HINDSIGHT_METRICS_MAX_LOOKBACK_SECONDS ?? "31536000",
    10,
  );
  const maxSeconds = Number.isFinite(configuredMax) && configuredMax > 0
    ? Math.max(60, configuredMax)
    : 31536000;
  const relativeSeconds = RELATIVE_SECONDS[filters.timeRange];
  if (relativeSeconds) {
    return { endSeconds: Math.floor(nowMs / 1000), rangeSeconds: Math.min(relativeSeconds, maxSeconds) };
  }

  const fromMs = Date.parse(`${filters.from}T00:00:00.000Z`);
  const requestedEndMs = Date.parse(`${filters.to}T00:00:00.000Z`) + 24 * 60 * 60 * 1000;
  const endMs = Math.min(Number.isFinite(requestedEndMs) ? requestedEndMs : nowMs, nowMs);
  const safeFromMs = Number.isFinite(fromMs) ? fromMs : endMs - maxSeconds * 1000;
  return {
    endSeconds: Math.floor(endMs / 1000),
    rangeSeconds: Math.max(60, Math.min(Math.ceil((endMs - safeFromMs) / 1000), maxSeconds)),
  };
}

async function queryCounter(
  baseUrl: string,
  metric: string,
  rangeSeconds: number,
  endSeconds: number,
  signal: AbortSignal,
) {
  const model = process.env.HINDSIGHT_EXTRACTION_MODEL ?? "gpt-4.1-mini";
  const expression = `sum(increase(${metric}{provider="openai",model="${model}",scope="retain_extract_facts"}[${rangeSeconds}s]))`;
  const url = new URL("/api/v1/query", baseUrl);
  url.searchParams.set("query", expression);
  url.searchParams.set("time", String(endSeconds));
  const response = await fetch(url, { signal, cache: "no-store" });
  if (!response.ok) {
    throw new Error(`Prometheus query failed with ${response.status}`);
  }
  const payload = (await response.json()) as PrometheusResponse;
  const raw = payload.data?.result?.[0]?.value?.[1];
  const value = Number(raw ?? 0);
  return Number.isFinite(value) ? Math.max(0, Math.round(value)) : 0;
}

export async function getHindsightTokenUsage(
  filters: DashboardFilters,
): Promise<HindsightTokenUsage | null> {
  const baseUrl = process.env.PROMETHEUS_URL?.trim();
  if (!baseUrl) {
    return null;
  }

  const { endSeconds, rangeSeconds } = metricWindow(filters);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 1500);
  try {
    const [inputTokens, cachedInputTokens, outputTokens] = await Promise.all([
      queryCounter(
        baseUrl,
        "hindsight_llm_tokens_input_tokens_total",
        rangeSeconds,
        endSeconds,
        controller.signal,
      ),
      queryCounter(
        baseUrl,
        "hindsight_llm_tokens_cached_input_tokens_total",
        rangeSeconds,
        endSeconds,
        controller.signal,
      ),
      queryCounter(
        baseUrl,
        "hindsight_llm_tokens_output_tokens_total",
        rangeSeconds,
        endSeconds,
        controller.signal,
      ),
    ]);
    return {
      inputTokens,
      cachedInputTokens: Math.min(inputTokens, cachedInputTokens),
      outputTokens,
      totalTokens: inputTokens + outputTokens,
    };
  } catch {
    return null;
  } finally {
    clearTimeout(timeout);
  }
}
