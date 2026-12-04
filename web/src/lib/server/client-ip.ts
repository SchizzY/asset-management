import { CLIENT_IP_HEADER } from "@/lib/auth-options";
import { trustedClientIp } from "@/lib/rate-limit";
import { readCapped } from "@/lib/server/request";

/** The request with CLIENT_IP_HEADER set by us only (see auth-options.ts): a value
 * the browser sent is dropped, and the trusted address, if any, put in its place. */
// Sign-in, sign-up and delete bodies are a few hundred bytes.
export const MAX_AUTH_BODY_BYTES = 8 * 1024;

/** null when the body is over MAX_AUTH_BODY_BYTES (the route answers 413). */
export async function withClientIp(
  request: Request,
  env: Record<string, string | undefined> = process.env,
): Promise<Request | null> {
  const headers = new Headers(request.headers);
  headers.delete(CLIENT_IP_HEADER);
  const ip = trustedClientIp(request.headers, env);
  if (ip) headers.set(CLIENT_IP_HEADER, ip);
  // A new Request from its parts (copying a NextRequest fails in Next's runtime).
  // Auth request bodies are a few hundred bytes, so reading them whole is fine.
  const hasBody = request.method !== "GET" && request.method !== "HEAD";
  const body = hasBody ? await readCapped(request, MAX_AUTH_BODY_BYTES) : null;
  if (hasBody && body === null) return null;
  return new Request(request.url, { method: request.method, headers, body });
}
