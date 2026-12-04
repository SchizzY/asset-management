// Server-only: reads the API key, so it must never be imported by a client component.
// The results page calls FastAPI directly from the server, the same way the POST
// route handler does, so the key never reaches the browser.

import type { AssessmentResult } from "./types";

const UPSTREAM_TIMEOUT_MS = 10_000;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type Lookup = { kind: "found"; result: AssessmentResult } | { kind: "not_found" };

/** Thrown when the API can't give an answer; the route's error boundary offers a retry. */
export class ResultUnavailable extends Error {}

export async function getAssessment(id: string): Promise<Lookup> {
  if (typeof window !== "undefined") throw new Error("getAssessment is server-only");
  // Anything that isn't an id never reaches the API.
  if (!UUID.test(id)) return { kind: "not_found" };

  const apiUrl = process.env.API_URL;
  const apiKey = process.env.API_KEY;
  if (!apiUrl || !apiKey) {
    console.error("API_URL and API_KEY must be set (see web/.env.example).");
    throw new ResultUnavailable("not configured");
  }

  let res: Response;
  try {
    res = await fetch(`${apiUrl}/assessments/${encodeURIComponent(id)}`, {
      headers: { "X-API-Key": apiKey },
      cache: "no-store",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
  } catch (e) {
    console.error("Assessment API unreachable:", e);
    throw new ResultUnavailable("unreachable");
  }
  if (res.status === 404) return { kind: "not_found" };
  if (!res.ok) {
    console.error(`Assessment API returned ${res.status}`);
    throw new ResultUnavailable(`status ${res.status}`);
  }
  return { kind: "found", result: (await res.json()) as AssessmentResult };
}
