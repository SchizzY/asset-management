// STATS_TOKEN unset or blank (docker-compose passes "" by default) means /stats is off.

import { afterEach, expect, test, vi } from "vitest";
import { NextRequest } from "next/server";
import { proxy } from "@/proxy";
import { statsToken, tokenMatches } from "./token";

// Not an admin (admins are covered in src/lib/admin/proxy.test.ts).
vi.mock("@/lib/admin/role", () => ({ currentAdmin: async () => null }));

const TOKEN = "t".repeat(40);
const stats = () => proxy(new NextRequest("http://localhost:3000/stats"));

afterEach(() => vi.unstubAllEnvs());

test.each(["", "   ", "\t\n"])("blank %j is off: proxy 404s and nothing matches", async (blank) => {
  vi.stubEnv("STATS_TOKEN", blank);
  expect(statsToken()).toBeNull();
  expect((await stats()).status).toBe(404);
  expect(tokenMatches(blank)).toBe(false);
  expect(tokenMatches("")).toBe(false);
});

test("unset is off", async () => {
  vi.stubEnv("STATS_TOKEN", undefined);
  expect((await stats()).status).toBe(404);
});

test("set: the page renders and only the token matches", async () => {
  vi.stubEnv("STATS_TOKEN", ` ${TOKEN} `);
  expect((await stats()).status).toBe(200);
  expect(tokenMatches(TOKEN)).toBe(true);
  expect(tokenMatches(TOKEN + "x")).toBe(false);
  expect(tokenMatches(undefined)).toBe(false);
});

test("other pages are unaffected when /stats is off, and get a CSP", async () => {
  vi.stubEnv("STATS_TOKEN", "");
  const res = await proxy(new NextRequest("http://localhost:3000/questionnaire"));
  expect(res.status).toBe(200);
  expect(res.headers.get("Content-Security-Policy")).toContain("nonce-");
});
