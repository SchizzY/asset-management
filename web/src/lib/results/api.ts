// Server-only: reads the API key, so it must never be imported by a client component.
// The results page calls FastAPI directly from the server, the same way the POST
// route handler does, so the key never reaches the browser. Each call carries the
// signed-in user's token; the API (and the database under it) shows each user only
// their own results, so anyone else's id is simply not found.

import { headers } from "next/headers";
import { connection } from "next/server";
import { apiCaller, apiHeaders } from "@/lib/auth";
import { LIMITS, check, clientKey } from "@/lib/rate-limit";
import type { AssessmentListItem, AssessmentResult, Summary } from "./types";

const UPSTREAM_TIMEOUT_MS = 10_000;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type Lookup =
  | { kind: "found"; result: AssessmentResult }
  | { kind: "not_found" }
  | { kind: "signed_out" }
  | { kind: "rate_limited" };

/** Thrown when the API can't give an answer; the route's error boundary offers a retry. */
export class ResultUnavailable extends Error {}

type Call =
  | { kind: "signed_out" }
  | { kind: "rate_limited" }
  | { kind: "response"; res: Response };

/** GET `path` on the API for the signed-in user, counted against LIMITS.results.
 * Throws ResultUnavailable when the API can't be asked. */
async function callApi(path: string): Promise<Call> {
  // One count per page view. This runs while the page streams, after its 200 has
  // been sent, so the page shows a message instead of answering 429. The AI summary
  // is part of the same view and isn't counted separately.
  // connection() first: the limiter reads the clock, which Next refuses during prerendering.
  await connection();
  const requestHeaders = await headers();
  let caller;
  try {
    caller = await apiCaller(requestHeaders);
  } catch (e) {
    console.error("Sign-in check failed:", e);
    throw new ResultUnavailable("auth unavailable");
  }
  if (!caller) return { kind: "signed_out" };
  if (!check(LIMITS.results, clientKey(requestHeaders, { userId: caller.userId })).ok) {
    return { kind: "rate_limited" };
  }

  const apiUrl = process.env.API_URL;
  const apiKey = process.env.API_KEY;
  if (!apiUrl || !apiKey) {
    console.error("API_URL and API_KEY must be set (see web/.env.example).");
    throw new ResultUnavailable("not configured");
  }

  try {
    const res = await fetch(`${apiUrl}${path}`, {
      headers: apiHeaders(apiKey, caller),
      cache: "no-store",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
    return { kind: "response", res };
  } catch (e) {
    console.error("Assessment API unreachable:", e);
    throw new ResultUnavailable("unreachable");
  }
}

export async function getAssessment(id: string): Promise<Lookup> {
  if (typeof window !== "undefined") throw new Error("getAssessment is server-only");
  // Anything that isn't an id never reaches the API.
  if (!UUID.test(id)) return { kind: "not_found" };
  const call = await callApi(`/assessments/${encodeURIComponent(id)}`);
  if (call.kind !== "response") return call;
  const { res } = call;
  if (res.status === 404) return { kind: "not_found" };
  if (!res.ok) {
    console.error(`Assessment API returned ${res.status}`);
    throw new ResultUnavailable(`status ${res.status}`);
  }
  return { kind: "found", result: (await res.json()) as AssessmentResult };
}

export type MyAssessments =
  | { kind: "found"; items: AssessmentListItem[] }
  | { kind: "signed_out" }
  | { kind: "rate_limited" };

/** The signed-in user's own results, newest first (at most 50; the API decides).
 * Counted like opening a result. Throws ResultUnavailable when the API can't answer. */
export async function listAssessments(): Promise<MyAssessments> {
  if (typeof window !== "undefined") throw new Error("listAssessments is server-only");
  const call = await callApi("/assessments");
  if (call.kind !== "response") return call;
  const { res } = call;
  if (!res.ok) {
    console.error(`Assessment API returned ${res.status}`);
    throw new ResultUnavailable(`status ${res.status}`);
  }
  return { kind: "found", items: (await res.json()) as AssessmentListItem[] };
}

// Writing a summary calls an AI model (up to ~25 s on the API side) the first time.
const SUMMARY_TIMEOUT_MS = 35_000;

/** The "In plain words" AI summary, or null if there isn't one. Never throws: the
 * section is optional and the rest of the page already says everything. */
export async function getSummary(id: string): Promise<Summary | null> {
  if (typeof window !== "undefined") throw new Error("getSummary is server-only");
  const apiUrl = process.env.API_URL;
  const apiKey = process.env.API_KEY;
  if (!UUID.test(id) || !apiUrl || !apiKey) return null;
  try {
    const caller = await apiCaller(await headers());
    if (!caller) return null;
    const res = await fetch(`${apiUrl}/assessments/${encodeURIComponent(id)}/summary`, {
      headers: apiHeaders(apiKey, caller),
      cache: "no-store",
      signal: AbortSignal.timeout(SUMMARY_TIMEOUT_MS),
    });
    if (!res.ok) return null;
    const summary = (await res.json()) as Summary;
    return summary.text ? summary : null;
  } catch (e) {
    console.error("Summary unavailable:", e);
    return null;
  }
}
