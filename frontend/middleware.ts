import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

import { dashboardLoginRedirect, SESSION_COOKIE } from "@/lib/auth-route";

export function middleware(request: NextRequest) {
  const hasSession = Boolean(request.cookies.get(SESSION_COOKIE)?.value);
  const target = dashboardLoginRedirect(request.nextUrl.pathname, hasSession);
  if (!target) {
    return NextResponse.next();
  }
  return NextResponse.redirect(new URL(target, request.url));
}

export const config = {
  matcher: ["/dashboard", "/dashboard/:path*"],
};
