// Server-only: who is an admin. Checked against the database on every request
// (no cache), so revoking takes effect at once.

import { unstable_rethrow } from "next/navigation";
import { auth } from "@/lib/auth";
import { authOptions } from "@/lib/auth-options";

/** Admin tokens' audience: the API's auth.current_admin checks it. A customer's
 * token (TOKEN_AUDIENCE) is refused there, and an admin token everywhere else. */
export const ADMIN_TOKEN_AUDIENCE = "asset-management-admin";
const ADMIN_TOKEN_SECONDS = 60;

export async function isAdmin(userId: string): Promise<boolean> {
  const { rowCount } = await authOptions.database.query("SELECT 1 FROM admins WHERE user_id = $1", [userId]);
  return rowCount === 1;
}

/** The signed-in admin's user id, or null: signed out, not an admin, or the check
 * failed (logged; failing closed). */
export async function currentAdmin(headers: Headers): Promise<string | null> {
  if (typeof window !== "undefined") throw new Error("currentAdmin is server-only");
  try {
    const session = await auth.api.getSession({ headers });
    if (!session) return null;
    return (await isAdmin(session.user.id)) ? session.user.id : null;
  } catch (e) {
    unstable_rethrow(e); // Next's own: a prerender pass ending, not a failure
    console.error("Admin check failed:", (e as Error).name);
    return null;
  }
}

/** A one-minute token telling the API this call is for admin `userId`. Minted
 * in-process only: Better Auth's signJWT is server-only and has no HTTP route.
 * Call it only with an id currentAdmin has just returned. */
export async function adminToken(userId: string): Promise<string> {
  const iat = Math.floor(Date.now() / 1000);
  const { token } = await auth.api.signJWT({
    body: { payload: { sub: userId, aud: ADMIN_TOKEN_AUDIENCE, iat, exp: iat + ADMIN_TOKEN_SECONDS } },
  });
  return token;
}
