import { NextRequest, NextResponse } from "next/server";

import { requireAuthenticatedUser } from "@/lib/auth";
import { getDashboardOverview } from "@/lib/dashboard";
import { parseFilters } from "@/lib/filters";

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  await requireAuthenticatedUser();
  const filters = parseFilters(request.nextUrl.searchParams);
  const overview = await getDashboardOverview({ ...filters, page: 1 });
  return NextResponse.json({ kpis: overview.kpis });
}
