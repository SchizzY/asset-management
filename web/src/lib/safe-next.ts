/** Where to go after signing in: a path on this site, or "/". Never another site
 * ("//evil.example", "https://…", "/\\evil.example" are all refused). */
export function safeNext(value: unknown): string {
  if (typeof value !== "string" || !value.startsWith("/")) return "/";
  if (value.startsWith("//") || value.startsWith("/\\")) return "/";
  try {
    const url = new URL(value, "http://n");
    return url.origin === "http://n" ? `${url.pathname}${url.search}` : "/";
  } catch {
    return "/";
  }
}

export const signInHref = (next: string) => `/sign-in?next=${encodeURIComponent(next)}`;
