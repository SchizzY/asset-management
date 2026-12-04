/** Where to go after signing in: a path on this site, or "/". Never another site
 * ("//evil.example", "https://…", "/\\evil.example" are all refused, and so is any
 * path that only becomes one of those once parsed, like "/.//evil.example"). */
export function safeNext(value: unknown): string {
  if (typeof value !== "string" || !value.startsWith("/")) return "/";
  if (value.startsWith("//") || value.startsWith("/\\")) return "/";
  try {
    const url = new URL(value, "http://n");
    const path = url.pathname;
    if (url.origin !== "http://n" || path.startsWith("//") || path.startsWith("/\\")) return "/";
    return `${path}${url.search}`;
  } catch {
    return "/";
  }
}

export const signInHref = (next: string) => `/sign-in?next=${encodeURIComponent(next)}`;
