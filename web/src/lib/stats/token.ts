// Server-only: interim access to /stats until accounts exist (CAP-22), when it
// becomes an admin role. The person types STATS_TOKEN once; it is kept in an
// httpOnly cookie scoped to /stats, so page scripts can't read it and it never
// appears in a URL, history or logs.

import { createHash, timingSafeEqual } from "node:crypto";

export const STATS_COOKIE = "asset_management_stats";
export const STATS_COOKIE_MAX_AGE = 8 * 60 * 60; // a working day, then type it again

const digest = (s: string) => createHash("sha256").update(s).digest();

/** STATS_TOKEN, or null when it's unset or blank (docker-compose passes "" by default). */
export const statsToken = (): string | null => process.env.STATS_TOKEN?.trim() || null;

/** True only when stats are on and `value` is the token (constant-time compare). */
export function tokenMatches(value: string | undefined): boolean {
  if (typeof window !== "undefined") throw new Error("tokenMatches is server-only");
  const token = statsToken();
  if (!token || !value) return false;
  return timingSafeEqual(digest(value), digest(token));
}
