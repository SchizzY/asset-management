import { NextResponse, type NextRequest } from "next/server";
import { currentAdmin } from "@/lib/admin/role";
import { statsToken } from "@/lib/stats/token";

/** The page's Content-Security-Policy, allowing only scripts that carry `nonce`. */
function contentSecurityPolicy(nonce: string, isDev: boolean): string {
  return [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${isDev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' blob: data:",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

const notFound = () => new NextResponse("Not found", { status: 404 });

export async function proxy(request: NextRequest) {
  // Checked here, before the page renders, because a page that has started
  // streaming can no longer answer with a 404. The pages check again.
  // - /admin: admins only; everyone else, signed in or not, gets a 404.
  // - /stats: admins, or anyone when STATS_TOKEN is set (blank counts as unset);
  //   they then type the token. Otherwise a 404.
  const { pathname } = request.nextUrl;
  if (pathname === "/admin" && !(await currentAdmin(request.headers))) return notFound();
  if (pathname === "/stats" && !statsToken() && !(await currentAdmin(request.headers))) {
    return notFound();
  }

  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const csp = contentSecurityPolicy(nonce, process.env.NODE_ENV === "development");

  // Next reads the nonce from the request's CSP header and puts it on its own scripts.
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("Content-Security-Policy", csp);

  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  matcher: [
    // Always, prefetches included, so these can't render for someone they're off for.
    "/stats",
    "/admin",
    {
      source: "/((?!api|_next/static|_next/image|favicon.ico).*)",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};
