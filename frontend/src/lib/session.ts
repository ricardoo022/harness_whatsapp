/**
 * Server-side session validation.
 *
 * Centralizes the real Better Auth session check for use in Server
 * Components and Route Handlers. Unlike proxy.ts (which only checks
 * the cookie), this calls the database to confirm the session is valid.
 */
import "server-only";

import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { auth } from "@/lib/auth";
import { ensureFrontendRuntimeConfig } from "@/lib/runtime-config";

/**
 * Returns the validated session, or redirects to /login.
 *
 * Must be called at the start of every Server Component and Route
 * Handler that requires authentication. Performs full (database)
 * validation, not just a cookie check.
 */
export async function requireSession() {
  ensureFrontendRuntimeConfig();

  const session = await auth.api.getSession({
    headers: await headers(),
  });

  if (!session) {
    redirect("/login");
  }

  return session;
}
