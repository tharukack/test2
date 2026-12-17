import { type NextRequest, NextResponse } from "next/server";

import { getAuthenticatedUser } from "@/lib/auth";
import { createVoiceTestTicket, voiceTestConfig } from "@/lib/voice-test";

export async function POST(request: NextRequest) {
  const headers = { "Cache-Control": "no-store" };
  const origin = request.headers.get("origin");
  const fetchSite = request.headers.get("sec-fetch-site");
  // The browser controls Fetch Metadata even when the dashboard sits behind a reverse proxy.
  if (!origin || (fetchSite ? fetchSite !== "same-origin" : origin !== request.nextUrl.origin)) {
    return NextResponse.json({ error: "Open the voice test from the dashboard." }, { status: 403, headers });
  }
  if (!await getAuthenticatedUser()) {
    return NextResponse.json({ error: "Sign in to start a voice test." }, { status: 401, headers });
  }
  const config = voiceTestConfig();
  if (!config) {
    return NextResponse.json({ error: "Voice test is unavailable. Check the dashboard configuration." }, { status: 503, headers });
  }
  return NextResponse.json({
    ticket: createVoiceTestTicket(origin, config.secret),
    websocketUrl: config.websocketUrl,
  }, { headers });
}
