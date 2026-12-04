// Server-only: the Better Auth instance (settings in auth-options.ts).

import { betterAuth } from "better-auth";
import { APIError } from "better-auth/api";
import { authOptions } from "./auth-options";

export const auth = betterAuth(authOptions);

/** The signed-in user's id, or null. Checks the session table every time. */
export async function currentUserId(headers: Headers): Promise<string | null> {
  const session = await auth.api.getSession({ headers });
  return session?.user.id ?? null;
}

/** A fresh 15-minute token for the API, or null when not signed in. */
export async function apiToken(headers: Headers): Promise<string | null> {
  try {
    const { token } = await auth.api.getToken({ headers });
    return token;
  } catch (e) {
    if (e instanceof APIError && e.statusCode === 401) return null;
    throw e;
  }
}
