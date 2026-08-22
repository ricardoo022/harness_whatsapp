/**
 * Script to create the first admin user.
 *
 * On a clean deploy there's no user yet — this script creates the initial
 * admin using the Better Auth API directly (no frontend signup needed).
 *
 * Usage:
 *   npx tsx scripts/seed-admin.ts
 *
 * Default credentials (change before any non-local use):
 *   email: admin@example.com
 *   password: change-me-in-production
 *
 * Optional environment variables:
 *   ADMIN_EMAIL    — overrides the default email
 *   ADMIN_PASSWORD — overrides the default password (min 8 chars)
 *   DATABASE_URL, BETTER_AUTH_SECRET (same as the frontend)
 *
 * Optional:
 *   ADMIN_NAME — display name (default: "Admin")
 *
 * The script is idempotent: if the email already exists, it won't create a duplicate.
 */

import { auth } from "../src/lib/auth";
import {
  DEFAULT_ADMIN_EMAIL,
  DEFAULT_ADMIN_NAME,
  DEFAULT_ADMIN_PASSWORD,
} from "../src/lib/admin-defaults";
import { isProductionEnvironment } from "../src/lib/runtime-config";

const ADMIN_EMAIL: string = process.env.ADMIN_EMAIL || DEFAULT_ADMIN_EMAIL;
const ADMIN_PASSWORD: string =
  process.env.ADMIN_PASSWORD || DEFAULT_ADMIN_PASSWORD;
const ADMIN_NAME: string = process.env.ADMIN_NAME || DEFAULT_ADMIN_NAME;

async function main() {
  console.log(`Creating admin: ${ADMIN_EMAIL}`);

  if (
    isProductionEnvironment() &&
    (ADMIN_EMAIL === DEFAULT_ADMIN_EMAIL ||
      ADMIN_PASSWORD === DEFAULT_ADMIN_PASSWORD)
  ) {
    console.error(
      "In production, set explicit ADMIN_EMAIL and ADMIN_PASSWORD before running the seed."
    );
    process.exit(1);
  }

  if (
    ADMIN_EMAIL === DEFAULT_ADMIN_EMAIL &&
    ADMIN_PASSWORD === DEFAULT_ADMIN_PASSWORD
  ) {
    console.log(
      "Using default credentials. Change them outside of local development."
    );
  }

  try {
    const result = await auth.api.signUpEmail({
      body: {
        email: ADMIN_EMAIL,
        password: ADMIN_PASSWORD,
        name: ADMIN_NAME,
      },
    });

    if (result.user) {
      console.log(`Admin created successfully: ${result.user.email}`);
    } else {
      console.log("Unexpected result:", result);
    }
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : String(error);

    // Better Auth returns an error if the email already exists
    if (message.includes("already") || message.includes("exists")) {
      console.log(`Admin ${ADMIN_EMAIL} already exists — nothing to do.`);
      return;
    }

    console.error("Error creating admin:", message);
    process.exit(1);
  }
}

main().then(() => process.exit(0));
