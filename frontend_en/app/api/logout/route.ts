import { NextRequest, NextResponse } from "next/server";

import { clearSession } from "@/lib/auth";

export async function POST(request: NextRequest) {
  await clearSession();
  return NextResponse.redirect(new URL("/login", request.url), 303);
}
