/**
 * Catch-all route for Better Auth.
 *
 * Every auth call (login, logout, session, etc.) goes through
 * /api/auth/* and is handled by Better Auth.
 */
import { auth } from "@/lib/auth";
import { ensureFrontendRuntimeConfig } from "@/lib/runtime-config";
import { toNextJsHandler } from "better-auth/next-js";

const handlers = toNextJsHandler(auth);

export async function GET(request: Request) {
  ensureFrontendRuntimeConfig();
  return handlers.GET(request);
}

export async function POST(request: Request) {
  ensureFrontendRuntimeConfig();
  return handlers.POST(request);
}
