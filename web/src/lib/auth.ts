// Server-only: the Better Auth instance (settings in auth-options.ts).

import { betterAuth } from "better-auth";
import { APIError } from "better-auth/api";
import { authOptions } from "./auth-options";

export const auth = betterAuth({
  ...authOptions,
  user: {
    deleteUser: {
      enabled: true,
      // Crypto-shredding (CAP-27): the API throws away the customer's data key first,
      // which makes their stored answers unreadable. If that fails, the login stays,
      // so they can try again rather than end up with no account and readable answers.
      beforeDelete: async (_user, request) => {
        if (!request || !(await eraseDataKey(request.headers))) {
          throw new APIError("SERVICE_UNAVAILABLE", {
            message: "We couldn't delete your data just now. Please try again.",
          });
        }
      },
    },
  },
});

/** Asks the API to delete the signed-in user's data key. True once it's gone. */
async function eraseDataKey(headers: Headers): Promise<boolean> {
  const apiUrl = process.env.API_URL;
  const apiKey = process.env.API_KEY;
  if (!apiUrl || !apiKey) return false;
  try {
    const caller = await apiCaller(headers);
    if (!caller) return false;
    const res = await fetch(`${apiUrl}/me/data-key`, {
      method: "DELETE",
      headers: apiHeaders(apiKey, caller),
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    });
    if (res.status !== 204) console.error(`Erasing a data key: the API returned ${res.status}`);
    return res.status === 204;
  } catch (e) {
    console.error("Erasing a data key failed:", e);
    return false;
  }
}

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
