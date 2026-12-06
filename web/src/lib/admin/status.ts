// Server-only: what the admin page shows about the running system. Never a secret's
// value (only whether it is set), never answers or anything about a customer.

import { unstable_rethrow } from "next/navigation";
import { limitsFromEnv, positiveInt } from "@/lib/rate-limit";
import { adminToken } from "./role";

const UPSTREAM_TIMEOUT_MS = 5_000;

/** GET /admin/status on the API (api/app/controllers/health.py). Times are ISO, since the API started. */
export type ApiStatus = {
  startedAt: string;
  checks: {
    database: "ok" | "down";
    market_data: "live" | "mixed" | "snapshot" | "unknown";
    ai_summary: "ready" | "cooling_down" | "not_configured";
  };
  versions: { scorer: string; recommender: string; summaryPrompt: string; input: number };
  marketData: { lastLiveAt: string | null; lastFallbackAt: string | null };
  aiSummary: {
    keySet: boolean;
    model: string;
    lastSuccessAt: string | null;
    lastFailureAt: string | null;
    lastFailureKind: string | null;
  };
  settings: { statsTokenSet: boolean; authIssuer: string; allowedHosts: string[]; corsOrigins: string[] };
};

export type ApiStatusLookup =
  | { kind: "ok"; status: ApiStatus }
  | { kind: "not_configured" } // no API_URL or API_KEY on the website
  | { kind: "refused" } // wrong API key, or the admin token wasn't accepted
  | { kind: "unreachable" };

export async function getApiStatus(adminId: string): Promise<ApiStatusLookup> {
  if (typeof window !== "undefined") throw new Error("getApiStatus is server-only");
  const apiUrl = process.env.API_URL;
  const apiKey = process.env.API_KEY;
  if (!apiUrl || !apiKey) return { kind: "not_configured" };
  try {
    const res = await fetch(`${apiUrl}/admin/status`, {
      headers: { "X-API-Key": apiKey, Authorization: `Bearer ${await adminToken(adminId)}` },
      cache: "no-store",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
    if (res.status === 401 || res.status === 403) {
      console.error(`Admin status: the API returned ${res.status}`);
      return { kind: "refused" };
    }
    if (!res.ok) {
      console.error(`Admin status: the API returned ${res.status}`);
      return { kind: "unreachable" };
    }
    return { kind: "ok", status: (await res.json()) as ApiStatus };
  } catch (e) {
    unstable_rethrow(e); // Next's own: a prerender pass ending, not an outage
    console.error("Admin status: API unreachable:", (e as Error).name);
    return { kind: "unreachable" };
  }
}

type Env = Record<string, string | undefined>;

/** The website's own settings, as the admin page shows them. */
export function webSettings(env: Env = process.env) {
  const limits = limitsFromEnv(env);
  return {
    publicUrl: env.BETTER_AUTH_URL?.trim() || null,
    trustProxy: env.TRUST_PROXY === "1",
    sharedMultiplier: positiveInt(env.RATE_LIMIT_SHARED_MULTIPLIER, 10),
    limits: {
      submitPerMinute: limits.submit.windows[0].max,
      submitPerDay: limits.submit.windows[1].max,
      resultsPerMinute: limits.results.windows[0].max,
      eventsPerMinute: limits.events.windows[0].max,
    },
    statsTokenSet: !!env.STATS_TOKEN?.trim(),
    apiConfigured: !!env.API_URL && !!env.API_KEY,
  };
}

export type WebSettings = ReturnType<typeof webSettings>;
