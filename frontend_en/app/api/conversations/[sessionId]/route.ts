import { NextResponse } from "next/server";

import { requireAuthenticatedUser } from "@/lib/auth";
import { getConversationDetail } from "@/lib/dashboard";

export const dynamic = "force-dynamic";

export async function GET(_: Request, context: { params: Promise<{ sessionId: string }> }) {
  await requireAuthenticatedUser();
  const { sessionId } = await context.params;
  const payload = await getConversationDetail(sessionId);

  if (!payload) {
    return NextResponse.json({ error: "Not found" }, { status: 404 });
  }

  return NextResponse.json(payload);
}
