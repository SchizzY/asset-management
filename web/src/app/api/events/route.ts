// Questionnaire steps reported by the browser, forwarded to the API's POST /events
// for the /stats page. Same checks as /api/assessments, a 1 KB cap and an
// allow-list of event types. The browser never waits on this, so once the request
// itself is acceptable the answer is 204, whatever happens upstream.

import { parseEvent } from "@/lib/events/schema";
import { LIMITS, checkRequest } from "@/lib/rate-limit";
import { isJson, isSameOrigin, jsonError as error, readCapped } from "@/lib/server/request";

const MAX_BODY_BYTES = 1024;
const UPSTREAM_TIMEOUT_MS = 3_000;

export async function POST(request: Request) {
  if (!isSameOrigin(request)) return error(403, "Origin not allowed.");
  const limited = checkRequest(LIMITS.events, request);
  if (limited instanceof Response) return limited;
  if (!isJson(request)) return error(415, "Content-Type must be application/json.");
  const body = await readCapped(request, MAX_BODY_BYTES);
  if (body === null) return error(413, "Request body too large.");
  const event = parseEvent(body);
  if (!event) return error(422, "Unknown event.");

  const apiUrl = process.env.API_URL;
  const apiKey = process.env.API_KEY;
  if (!apiUrl || !apiKey) return new Response(null, { status: 204 });
  try {
    const upstream = await fetch(`${apiUrl}/events`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-API-Key": apiKey },
      body: JSON.stringify(event),
      cache: "no-store",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
    if (!upstream.ok) console.warn(`Events API returned ${upstream.status}`);
  } catch (e) {
    console.warn("Events API unreachable:", (e as Error).name);
  }
  return new Response(null, { status: 204 });
}
