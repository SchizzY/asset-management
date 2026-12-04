// Server-only: reads the API key and the stats token.

import { statsToken } from "./token";
import type { Stats } from "./types";

const UPSTREAM_TIMEOUT_MS = 10_000;

export type StatsLookup =
  | { kind: "ok"; stats: Stats }
  | { kind: "refused" } // the API's STATS_TOKEN is unset or differs from the website's
  | { kind: "unavailable" };

export const PERIODS = [7, 30] as const;

/** `?days=` as 7 or 30; anything else means all time. */
export const periodFrom = (days: unknown): number | null =>
  PERIODS.find((p) => String(p) === days) ?? null;

export async function getStats(days: number | null): Promise<StatsLookup> {
  if (typeof window !== "undefined") throw new Error("getStats is server-only");
  const apiUrl = process.env.API_URL;
  const apiKey = process.env.API_KEY;
  const token = statsToken();
  if (!apiUrl || !apiKey || !token) {
    console.error("API_URL, API_KEY and STATS_TOKEN must be set for /stats.");
    return { kind: "unavailable" };
  }
  try {
    const res = await fetch(`${apiUrl}/stats${days ? `?days=${days}` : ""}`, {
      headers: { "X-API-Key": apiKey, "X-Stats-Token": token },
      cache: "no-store",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
    if (res.status === 403 || res.status === 404) {
      console.error(`Stats API returned ${res.status}: check STATS_TOKEN matches in web and api.`);
      return { kind: "refused" };
    }
    if (!res.ok) {
      console.error(`Stats API returned ${res.status}`);
      return { kind: "unavailable" };
    }
    return { kind: "ok", stats: (await res.json()) as Stats };
  } catch (e) {
    console.error("Stats API unreachable:", (e as Error).name);
    return { kind: "unavailable" };
  }
}
