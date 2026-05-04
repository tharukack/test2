import { NextResponse } from "next/server";

import { requireAuthenticatedUser } from "@/lib/auth";
import { endConversationSessionManually } from "@/lib/dashboard";

export const dynamic = "force-dynamic";

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export async function POST(_: Request, context: { params: Promise<{ sessionId: string }> }) {
  await requireAuthenticatedUser();
  const { sessionId } = await context.params;

  if (!UUID_PATTERN.test(sessionId)) {
    return NextResponse.json({ error: "Invalid session id" }, { status: 400 });
  }

  const result = await endConversationSessionManually(sessionId);

  if (result.status === "ended") {
    return NextResponse.json({ ok: true, session: result.session });
  }

  if (result.status === "not_found") {
    return NextResponse.json({ error: "Session not found" }, { status: 404 });
  }

  if (result.status === "already_ended") {
    return NextResponse.json({ error: "Session is already ended" }, { status: 409 });
  }

  return NextResponse.json(
    { error: "Session can only be manually ended after it has been open for 48 hours" },
    { status: 409 },
  );
}
