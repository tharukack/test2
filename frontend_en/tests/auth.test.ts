import { describe, expect, it, vi } from "vitest";

vi.mock("next/headers", () => ({
  cookies: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  redirect: vi.fn(),
}));

vi.mock("@/lib/config", () => ({
  getAdminCredentials: () => ({ username: "admin", password: "secret" }),
  getSessionSecret: () => "top-secret",
  shouldUseSessionCookieSecure: () => false,
}));

describe("auth validation", async () => {
  const { isValidAdminLogin } = await import("@/lib/auth");

  it("accepts the configured admin credentials", () => {
    expect(isValidAdminLogin("admin", "secret")).toBe(true);
  });

  it("rejects invalid credentials", () => {
    expect(isValidAdminLogin("admin", "wrong")).toBe(false);
  });
});
