// GET /api/health: the web app is serving, and can it reach the API's /health?
//
// For Docker and monitoring. Always 200 while this server answers (the API being
// down shouldn't get the web container restarted); `status` says whether the API
// is fine. Short codes only: no URLs, hosts or error text. Shape:
//
//   {"status": "ok" | "degraded",
//    "checks": {"web": "ok",
//               "api": "ok" | "degraded" | "down" | "unreachable" | "not_configured"}}

import { connection } from "next/server";

const API_TIMEOUT_MS = 2_000;

export type ApiCheck = "ok" | "degraded" | "down" | "unreachable" | "not_configured";

async function checkApi(): Promise<ApiCheck> {
  const apiUrl = process.env.API_URL;
  if (!apiUrl) return "not_configured";
  try {
    // /health needs no key, so none is sent.
    const res = await fetch(`${apiUrl}/health`, {
      cache: "no-store",
      signal: AbortSignal.timeout(API_TIMEOUT_MS),
    });
    const body: unknown = await res.json().catch(() => null);
    const status = (body as { status?: unknown } | null)?.status;
    if (status === "ok" || status === "degraded" || status === "down") return status;
    return "unreachable"; // something answered, but not our API
  } catch {
    return "unreachable";
  }
}

export async function GET() {
  await connection(); // always at request time, never prerendered
  const api = await checkApi();
  return Response.json(
    { status: api === "ok" ? "ok" : "degraded", checks: { web: "ok", api } },
    { headers: { "Cache-Control": "no-store" } },
  );
}
