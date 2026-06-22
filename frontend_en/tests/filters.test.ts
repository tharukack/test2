import { describe, expect, it } from "vitest";

import { formatFilterDate, getDefaultDateRange, parseFilters, toSearchParams } from "@/lib/filters";

describe("parseFilters", () => {
  it("formats selected calendar dates without UTC date shifting", () => {
    expect(formatFilterDate(new Date(2026, 4, 4))).toBe("2026-05-04");
  });

  it("applies defaults for dates, paging, and sorting", () => {
    const result = parseFilters({});
    const defaults = getDefaultDateRange();

    expect(result.from).toBe(defaults.from);
    expect(result.to).toBe(defaults.to);
    expect(result.page).toBe(1);
    expect(result.pageSize).toBe(25);
    expect(result.sortBy).toBe("started_at");
    expect(result.sortDir).toBe("desc");
    expect(result.timeRange).toBe("all");
  });

  it("keeps only supported dashboard time ranges", () => {
    expect(parseFilters({ timeRange: "last_hour" }).timeRange).toBe("last_hour");
    expect(parseFilters({ timeRange: "last_3_hours" }).timeRange).toBe("last_3_hours");
    expect(parseFilters({ timeRange: "last_6_hours" }).timeRange).toBe("last_6_hours");
    expect(parseFilters({ timeRange: "last_12_hours" }).timeRange).toBe("last_12_hours");
    expect(parseFilters({ timeRange: "last_3_days" }).timeRange).toBe("last_3_days");
    expect(parseFilters({ timeRange: "invalid" }).timeRange).toBe("all");
  });

  it("keeps only supported boolean flags", () => {
    const result = parseFilters({
      isSmallTalk: "true",
      needsWebSearch: "false",
      syncedWithHb: "maybe",
    });

    expect(result.isSmallTalk).toBe("true");
    expect(result.needsWebSearch).toBe("false");
    expect(result.syncedWithHb).toBe("");
  });

  it("serializes only meaningful values", () => {
    const query = toSearchParams({
      patientId: "123",
      status: "",
      page: 2,
    });

    expect(query).toContain("userId=123");
    expect(query).toContain("page=2");
    expect(query).not.toContain("status=");
  });

  it("supports userId as alias for patient filters", () => {
    const result = parseFilters({
      userId: "user-1",
    });

    expect(result.patientId).toBe("user-1");
  });

  it("serializes patientId as userId query param", () => {
    const query = toSearchParams({
      patientId: "user-99",
    });

    expect(query).toContain("userId=user-99");
    expect(query).not.toContain("patientId=");
  });
});
