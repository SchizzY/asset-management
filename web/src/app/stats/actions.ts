"use server";

import { cookies, headers } from "next/headers";
import { STATS_COOKIE, STATS_COOKIE_MAX_AGE, tokenMatches } from "@/lib/stats/token";

export type UnlockState = { error: string | null };

/** Checks the typed token and, if right, keeps it in an httpOnly cookie for /stats. */
export async function unlock(_: UnlockState, form: FormData): Promise<UnlockState> {
  const token = form.get("token");
  if (typeof token !== "string" || !tokenMatches(token.trim())) {
    return { error: "That token isn't right. Check it and try again." };
  }
  // Secure when the site is served over https; plain http (a local or test machine)
  // would otherwise drop the cookie.
  const origin = (await headers()).get("origin") ?? "";
  (await cookies()).set(STATS_COOKIE, token.trim(), {
    httpOnly: true,
    sameSite: "strict",
    secure: origin.startsWith("https://"),
    path: "/stats",
    maxAge: STATS_COOKIE_MAX_AGE,
  });
  return { error: null };
}

export async function lock(): Promise<void> {
  (await cookies()).delete({ name: STATS_COOKIE, path: "/stats" });
}
