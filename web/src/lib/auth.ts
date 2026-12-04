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

/** Who an API call is for: the signed-in user and a fresh 15-minute token. */
export type ApiCaller = { userId: string; token: string };

/** The caller for an API request, or null when not signed in. One session lookup:
 * the user id is read back from the token Better Auth has just signed for us. */
export async function apiCaller(headers: Headers): Promise<ApiCaller | null> {
  let token: string;
  try {
    ({ token } = await auth.api.getToken({ headers }));
  } catch (e) {
    if (e instanceof APIError && e.statusCode === 401) return null;
    throw e;
  }
  const payload = JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString()) as { sub?: unknown };
  if (typeof payload.sub !== "string" || !payload.sub) throw new Error("token without a subject");
  return { userId: payload.sub, token };
}

/** Headers for a call to the API on behalf of `caller`. */
export const apiHeaders = (apiKey: string, caller: ApiCaller) => ({
  "X-API-Key": apiKey,
  Authorization: `Bearer ${caller.token}`,
});
