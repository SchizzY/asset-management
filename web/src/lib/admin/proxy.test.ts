// /admin is for admins only; /stats lets admins in without STATS_TOKEN.

import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { NextRequest } from "next/server";

const currentAdmin = vi.fn<(h: Headers) => Promise<string | null>>();
vi.mock("@/lib/admin/role", () => ({ currentAdmin: (h: Headers) => currentAdmin(h) }));
const { proxy } = await import("@/proxy");

const get = (path: string, headers: Record<string, string> = {}) =>
  proxy(new NextRequest(`http://localhost:3000${path}`, { headers }));

beforeEach(() => currentAdmin.mockReset());
afterEach(() => vi.unstubAllEnvs());

test("signed out or not an admin: /admin is a 404", async () => {
  currentAdmin.mockResolvedValue(null);
  expect((await get("/admin")).status).toBe(404);
  expect((await get("/admin?days=7", { cookie: "better-auth.session_token=forged" })).status).toBe(404);
  expect((await get("/admin", { rsc: "1" })).status).toBe(404);
});

test("an admin gets /admin, with the page's CSP", async () => {
  currentAdmin.mockResolvedValue("admin-id");
  const res = await get("/admin");
  expect(res.status).toBe(200);
  expect(res.headers.get("Content-Security-Policy")).toContain("nonce-");
});

test("the check gets the browser's own cookies", async () => {
  currentAdmin.mockResolvedValue(null);
  await get("/admin", { cookie: "a=b" });
  expect(currentAdmin.mock.calls[0][0].get("cookie")).toBe("a=b");
});

test("/stats without STATS_TOKEN: admins only", async () => {
  vi.stubEnv("STATS_TOKEN", "");
  currentAdmin.mockResolvedValue(null);
  expect((await get("/stats")).status).toBe(404);
  currentAdmin.mockResolvedValue("admin-id");
  expect((await get("/stats")).status).toBe(200);
});

test("/stats with STATS_TOKEN: open to the token form, no admin lookup", async () => {
  vi.stubEnv("STATS_TOKEN", "t".repeat(40));
  expect((await get("/stats")).status).toBe(200);
  expect(currentAdmin).not.toHaveBeenCalled();
});

test("other pages never look up the admin role", async () => {
  await get("/questionnaire");
  await get("/account");
  expect(currentAdmin).not.toHaveBeenCalled();
});
