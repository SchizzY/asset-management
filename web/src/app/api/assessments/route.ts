// Server-side proxy to the FastAPI backend.
//
// The browser posts here (same origin). This handler adds the secret X-API-Key
// and forwards to FastAPI server-to-server, so the key never reaches the client
// and the API refuses anything that didn't come through this server.
//
// Submitting needs a signed-in user (401 otherwise). The call carries a 15-minute
// token saying who it's for, and the API stores the row as theirs.

import { apiCaller, apiHeaders, type ApiCaller } from "@/lib/auth";
import { LIMITS, checkRequest, withRateLimitHeaders } from "@/lib/rate-limit";
import { isJson, isSameOrigin, isUuid, jsonError as error, readCapped } from "@/lib/server/request";

const MAX_BODY_BYTES = 16 * 1024;
const UPSTREAM_TIMEOUT_MS = 10_000;

export async function POST(request: Request) {
  const apiUrl = process.env.API_URL;
  const apiKey = process.env.API_KEY;
  if (!apiUrl || !apiKey) {
    console.error("API_URL and API_KEY must be set (see web/.env.example).");
    return error(500, "The service isn't configured.");
  }

  if (!isSameOrigin(request)) return error(403, "Origin not allowed.");

  let caller: ApiCaller | null;
  try {
    caller = await apiCaller(request.headers);
  } catch (e) {
    console.error("Sign-in check failed:", e);
    return error(502, "The service is unavailable. Please try again.");
  }
  if (!caller) return error(401, "Sign in to submit your answers.");

  // Counted per user, before the body is read; every response from here on carries RateLimit-*.
  const limited = checkRequest(LIMITS.submit, request, caller.userId);
  if (limited instanceof Response) return limited;
  return withRateLimitHeaders(await forward(request, apiUrl, apiKey, caller), limited);
}

async function forward(
  request: Request,
  apiUrl: string,
  apiKey: string,
  caller: ApiCaller,
): Promise<Response> {
  if (!isJson(request)) return error(415, "Content-Type must be application/json.");

  const body = await readCapped(request, MAX_BODY_BYTES);
  if (body === null) return error(413, "Request body too large.");

  const visitId = request.headers.get("x-visit-id");
  let upstream: Response;
  try {
    upstream = await fetch(`${apiUrl}/assessments`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...apiHeaders(apiKey, caller),
        // The questionnaire visit, for the /stats funnel; dropped unless it's a uuid.
        ...(isUuid(visitId) ? { "X-Visit-Id": visitId } : {}),
      },
      body,
      cache: "no-store",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
  } catch (e) {
    console.error("Assessment API unreachable:", e);
    return error(502, "The service is unavailable. Please try again.");
  }

  // Pass through outcomes the customer can act on; hide the rest (a 401 here
  // means our key is wrong, which is our problem, not theirs).
  if ([201, 413, 415, 422].includes(upstream.status)) {
    return new Response(await upstream.text(), {
      status: upstream.status,
      headers: { "Content-Type": "application/json" },
    });
  }
  console.error(`Assessment API returned ${upstream.status}`);
  return error(502, "The service is unavailable. Please try again.");
}
