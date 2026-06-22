import { DashboardFilters } from "@/lib/types";

const DEFAULT_PAGE_SIZE = 25;
const SORT_FIELDS = new Set(["started_at", "ended_at", "patient_id", "status"]);
const SORT_DIRECTIONS = new Set(["asc", "desc"]);
const TIME_RANGES = new Set([
  "all",
  "last_hour",
  "last_3_hours",
  "last_6_hours",
  "last_12_hours",
  "last_day",
  "last_3_days",
  "last_week",
  "last_two_weeks",
  "last_month",
  "last_three_months",
  "last_year",
]);

export function formatFilterDate(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function getDefaultDateRange() {
  const to = new Date();
  return {
    from: "1970-01-01",
    to: formatFilterDate(to),
  };
}

function clampPositiveInt(value: string | null, fallback: number): number {
  const parsed = Number.parseInt(value ?? "", 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

function normalizeText(value: string | null): string {
  return (value ?? "").trim();
}

function normalizeFlag(value: string | null): string {
  return value === "true" || value === "false" ? value : "";
}

function normalizeTimeRange(value: string | null): DashboardFilters["timeRange"] {
  return TIME_RANGES.has(value ?? "") ? (value as DashboardFilters["timeRange"]) : "all";
}

export function parseFilters(input: URLSearchParams | Record<string, string | string[] | undefined>): DashboardFilters {
  const params =
    input instanceof URLSearchParams
      ? input
      : new URLSearchParams(
          Object.entries(input).flatMap(([key, value]) => {
            if (Array.isArray(value)) {
              return value.map((entry) => [key, entry]);
            }
            return value ? [[key, value]] : [];
          }),
        );

  const defaults = getDefaultDateRange();
  const sortBy = params.get("sortBy") ?? "started_at";
  const sortDir = params.get("sortDir") ?? "desc";

  return {
    from: normalizeText(params.get("from")) || defaults.from,
    to: normalizeText(params.get("to")) || defaults.to,
    timeRange: normalizeTimeRange(params.get("timeRange")),
    patientId: normalizeText(params.get("userId")) || normalizeText(params.get("patientId")),
    sessionId: normalizeText(params.get("sessionId")),
    deviceId: normalizeText(params.get("deviceId")),
    status: normalizeText(params.get("status")),
    isSmallTalk: normalizeFlag(params.get("isSmallTalk")),
    needsWebSearch: normalizeFlag(params.get("needsWebSearch")),
    syncedWithHb: normalizeFlag(params.get("syncedWithHb")),
    intent: normalizeText(params.get("intent")),
    category: normalizeText(params.get("category")),
    subcategory: normalizeText(params.get("subcategory")),
    responseSource: normalizeText(params.get("responseSource")),
    page: clampPositiveInt(params.get("page"), 1),
    pageSize: clampPositiveInt(params.get("pageSize"), DEFAULT_PAGE_SIZE),
    sortBy: SORT_FIELDS.has(sortBy) ? (sortBy as DashboardFilters["sortBy"]) : "started_at",
    sortDir: SORT_DIRECTIONS.has(sortDir) ? (sortDir as DashboardFilters["sortDir"]) : "desc",
  };
}

export function toSearchParams(filters: Partial<DashboardFilters>): string {
  const params = new URLSearchParams();

  Object.entries(filters).forEach(([key, value]) => {
    if (value === "" || value === undefined || value === null) {
      return;
    }
    if (key === "patientId") {
      params.set("userId", String(value));
      return;
    }
    params.set(key, String(value));
  });

  return params.toString();
}
