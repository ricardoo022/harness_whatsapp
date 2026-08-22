import { NextResponse } from "next/server";
import { headers } from "next/headers";
import { auth } from "@/lib/auth";
import { getQueue } from "@/lib/api";
import { ensureFrontendRuntimeConfig } from "@/lib/runtime-config";

/**
 * Route Handler that proxies the internal queue API.
 *
 * The Client Component polls this endpoint (every 5s), without
 * exposing the FastAPI URL/token to the browser.
 *
 * Validates the Better Auth session before returning data —
 * without this, any unauthenticated client could access the queue.
 */
export async function GET() {
  ensureFrontendRuntimeConfig();

  // Validates the real session (database), not just the cookie
  const session = await auth.api.getSession({
    headers: await headers(),
  });

  if (!session) {
    return NextResponse.json({ error: "Not authenticated" }, { status: 401 });
  }

  try {
    const data = await getQueue();
    return NextResponse.json(data);
  } catch (error) {
    const message =
      error instanceof Error ? error.message : "Error fetching queue";
    return NextResponse.json({ error: message }, { status: 502 });
  }
}
