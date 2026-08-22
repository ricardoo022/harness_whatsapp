/**
 * Admin panel auth proxy (Next.js 16+).
 *
 * Checks for the Better Auth session cookie. If missing, redirects to /login.
 *
 * Only checks the cookie (no database call) to avoid blocking requests
 * with I/O latency. Full session validation happens in the
 * pages/Server Components.
 */
import { NextRequest, NextResponse } from "next/server";
import { getSessionCookie } from "better-auth/cookies";

export function proxy(request: NextRequest) {
  const sessionCookie = getSessionCookie(request);

  if (!sessionCookie) {
    return NextResponse.redirect(new URL("/login", request.url));
  }

  return NextResponse.next();
}

// Protects every panel route except login, API, and static files
export const config = {
  matcher: [
    "/((?!login|api|_next/static|_next/image|favicon.ico).*)",
  ],
};
