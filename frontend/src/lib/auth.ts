/**
 * Server-side Better Auth configuration.
 *
 * Uses the same PostgreSQL database as the project, with a separate
 * logical schema ("auth") to keep auth tables isolated from the
 * application's own tables.
 *
 * This file only runs on the server — never in the browser.
 */
import { betterAuth } from "better-auth";
import { nextCookies } from "better-auth/next-js";
import { Pool } from "pg";

export const authPool = new Pool({
  connectionString: process.env.DATABASE_URL,
  options: "-c search_path=auth,public",
});

export const auth = betterAuth({
  // Connects to the same PostgreSQL database, but uses the "auth" schema
  // for logical separation. search_path ensures Better Auth's tables
  // (user, session, account, etc.) live in auth.user, auth.session —
  // with no conflict against the application's own tables.
  database: authPool,

  emailAndPassword: {
    enabled: true,
  },

  // nextCookies lets Server Actions and Route Handlers manage
  // session cookies automatically.
  plugins: [nextCookies()],
});
