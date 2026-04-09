import { NextRequest, NextResponse } from "next/server";

import { requireAuthenticatedUser } from "@/lib/auth";
import { getConversations } from "@/lib/dashboard";
import { parseFilters } from "@/lib/filters";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  await requireAuthenticatedUser();
  const filters = parseFilters(request.nextUrl.searchParams);
  const payload = await getConversations(filters);
  return NextResponse.json(payload);
}
