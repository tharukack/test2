import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { createHmac, timingSafeEqual } from "node:crypto";

import { getAdminCredentials, getSessionSecret, shouldUseSessionCookieSecure } from "@/lib/config";

const COOKIE_NAME = "bugsy_dashboard_session";

function sign(payload: string): string {
  return createHmac("sha256", getSessionSecret()).update(payload).digest("hex");
}

function encodeToken(username: string): string {
  const payload = JSON.stringify({
    username,
    issuedAt: Date.now(),
  });
  const base = Buffer.from(payload).toString("base64url");
  const signature = sign(base);
  return `${base}.${signature}`;
}

function decodeToken(token: string | undefined): { username: string } | null {
  if (!token) {
    return null;
  }

  const [base, signature] = token.split(".");
  if (!base || !signature) {
    return null;
  }

  const expected = sign(base);
  const actualBuffer = Buffer.from(signature);
  const expectedBuffer = Buffer.from(expected);

  if (
    actualBuffer.length !== expectedBuffer.length ||
    !timingSafeEqual(actualBuffer, expectedBuffer)
  ) {
    return null;
  }

  try {
    const payload = JSON.parse(Buffer.from(base, "base64url").toString("utf8")) as {
      username?: string;
    };
    if (!payload.username) {
      return null;
    }
    return { username: payload.username };
  } catch {
    return null;
  }
}

export function isValidAdminLogin(username: string, password: string): boolean {
  const expected = getAdminCredentials();
  return username === expected.username && password === expected.password;
}

export async function createSession(username: string): Promise<void> {
  const store = await cookies();
  store.set(COOKIE_NAME, encodeToken(username), {
    httpOnly: true,
    sameSite: "lax",
    secure: shouldUseSessionCookieSecure(),
    path: "/",
    maxAge: 60 * 60 * 12,
  });
}

export async function clearSession(): Promise<void> {
  const store = await cookies();
  store.set(COOKIE_NAME, "", {
    httpOnly: true,
    sameSite: "lax",
    secure: shouldUseSessionCookieSecure(),
    path: "/",
    maxAge: 0,
  });
}

export async function getAuthenticatedUser(): Promise<string | null> {
  const store = await cookies();
  return decodeToken(store.get(COOKIE_NAME)?.value)?.username ?? null;
}

export async function requireAuthenticatedUser(): Promise<string> {
  const username = await getAuthenticatedUser();
  if (!username) {
    redirect("/login");
  }
  return username;
}
