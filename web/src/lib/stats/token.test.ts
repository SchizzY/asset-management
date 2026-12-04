// STATS_TOKEN unset or blank (docker-compose passes "" by default) means /stats is off.

import { afterEach, expect, test, vi } from "vitest";
import { proxy } from "@/proxy";
import { statsToken, tokenMatches } from "./token";

const TOKEN = "t".repeat(40);

afterEach(() => vi.unstubAllEnvs());

test.each(["", "   ", "\t\n"])("blank %j is off: proxy 404s and nothing matches", (blank) => {
  vi.stubEnv("STATS_TOKEN", blank);
  expect(statsToken()).toBeNull();
  expect(proxy().status).toBe(404);
  expect(tokenMatches(blank)).toBe(false);
  expect(tokenMatches("")).toBe(false);
});

test("unset is off", () => {
  vi.stubEnv("STATS_TOKEN", undefined);
  expect(proxy().status).toBe(404);
});

test("set: the page renders and only the token matches", () => {
  vi.stubEnv("STATS_TOKEN", ` ${TOKEN} `);
  expect(proxy().status).toBe(200);
  expect(tokenMatches(TOKEN)).toBe(true);
  expect(tokenMatches(TOKEN + "x")).toBe(false);
  expect(tokenMatches(undefined)).toBe(false);
});
