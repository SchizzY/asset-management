// Server-side proxy to the FastAPI backend.
//
// The browser posts here (same origin). This handler adds the secret X-API-Key
// and forwards to FastAPI server-to-server, so the key never reaches the client
// and the API refuses anything that didn't come through this server.

import { LIMITS, checkRequest, withRateLimitHeaders } from "@/lib/rate-limit";

const MAX_BODY_BYTES = 16 * 1024;
const UPSTREAM_TIMEOUT_MS = 10_000;

const error = (status: number, detail: string) => Response.json({ detail }, { status });

/** Only accept requests sent by our own pages (blocks cross-site form posts). */
function isSameOrigin(request: Request): boolean {
  const origin = request.headers.get("origin");
  if (!origin) return false;
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}

/** The body as text, or null as soon as it passes `limit` bytes. */
async function readCapped(request: Request, limit: number): Promise<string | null> {
  if (!request.body) return "";
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > limit) {
      await reader.cancel();
      return null;
    }
    chunks.push(value);
  }
  return new TextDecoder().decode(Buffer.concat(chunks));
}

export async function POST(request: Request) {
  const apiUrl = process.env.API_URL;
  const apiKey = process.env.API_KEY;
  if (!apiUrl || !apiKey) {
    console.error("API_URL and API_KEY must be set (see web/.env.example).");
    return error(500, "The service isn't configured.");
  }

  if (!isSameOrigin(request)) return error(403, "Origin not allowed.");

  // Counted before the body is read; every response from here on carries RateLimit-*.
  const limited = checkRequest(LIMITS.submit, request);
  if (limited instanceof Response) return limited;
  return withRateLimitHeaders(await forward(request, apiUrl, apiKey), limited);
}

async function forward(request: Request, apiUrl: string, apiKey: string): Promise<Response> {
  const mediaType = request.headers.get("content-type")?.split(";")[0].trim().toLowerCase();
  if (mediaType !== "application/json") {
    return error(415, "Content-Type must be application/json.");
  }

  const declared = Number(request.headers.get("content-length") ?? 0);
  if (declared > MAX_BODY_BYTES) return error(413, "Request body too large.");
  // Content-Length can be missing or wrong, so count while reading and stop early
  // instead of buffering whatever the client sends.
  const body = await readCapped(request, MAX_BODY_BYTES);
  if (body === null) return error(413, "Request body too large.");

  let upstream: Response;
  try {
    upstream = await fetch(`${apiUrl}/assessments`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-API-Key": apiKey },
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
