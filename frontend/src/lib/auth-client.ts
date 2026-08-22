/**
 * Auth client for client-side components.
 *
 * Exports hooks and functions for login, logout, and session access.
 * The baseURL points at the frontend itself (Next.js), which forwards
 * calls to Better Auth via /api/auth/[...all].
 */
import { createAuthClient } from "better-auth/react";

export const {
  changePassword,
  signIn,
  signUp,
  signOut,
  useSession,
} = createAuthClient();
