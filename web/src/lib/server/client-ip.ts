import { CLIENT_IP_HEADER } from "@/lib/auth-options";
import { trustedClientIp } from "@/lib/rate-limit";

/** The request with CLIENT_IP_HEADER set by us only (see auth-options.ts): a value
 * the browser sent is dropped, and the trusted address, if any, put in its place. */
export async function withClientIp(
  request: Request,
  env: Record<string, string | undefined> = process.env,
): Promise<Request> {
  const headers = new Headers(request.headers);
  headers.delete(CLIENT_IP_HEADER);
  const ip = trustedClientIp(request.headers, env);
  if (ip) headers.set(CLIENT_IP_HEADER, ip);
  // A new Request from its parts (copying a NextRequest fails in Next's runtime).
  // Auth request bodies are a few hundred bytes, so reading them whole is fine.
  const hasBody = request.method !== "GET" && request.method !== "HEAD";
  return new Request(request.url, {
    method: request.method,
    headers,
    body: hasBody ? await request.arrayBuffer() : null,
  });
}
