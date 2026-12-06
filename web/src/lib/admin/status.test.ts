import { expect, test } from "vitest";
import { healthRows, settingRows } from "@/components/admin/admin-view";
import type { ApiStatus } from "./status";
import { webSettings } from "./status";

const SECRETS = {
  API_KEY: "api-key-" + "k".repeat(40),
  STATS_TOKEN: "stats-" + "s".repeat(40),
  BETTER_AUTH_SECRET: "auth-secret-" + "a".repeat(40),
  AUTH_DATABASE_URL: "postgres://asset_management_auth:db-password-xyz@db:5432/asset-management",
};
const ENV = { ...SECRETS, API_URL: "http://api:8001", BETTER_AUTH_URL: "http://localhost:3000", TRUST_PROXY: "1" };

const STATUS: ApiStatus = {
  startedAt: "2026-12-04T10:00:00+00:00",
  checks: { database: "ok", market_data: "snapshot", ai_summary: "ready" },
  versions: { scorer: "scoring_v2", recommender: "recommendation_v1", summaryPrompt: "summary_v2", input: 1 },
  marketData: { lastLiveAt: null, lastFallbackAt: "2026-12-04T11:00:00+00:00" },
  aiSummary: { keySet: true, model: "m", lastSuccessAt: null, lastFailureAt: null, lastFailureKind: null },
  settings: { statsTokenSet: true, authIssuer: "http://localhost:3000", allowedHosts: ["api"], corsOrigins: [] },
};

test("web settings: plain values, and yes/no for secrets", () => {
  const web = webSettings(ENV);
  expect(web).toEqual({
    publicUrl: "http://localhost:3000",
    trustProxy: true,
    sharedMultiplier: 10,
    limits: { submitPerMinute: 10, submitPerDay: 50, resultsPerMinute: 60, eventsPerMinute: 120 },
    statsTokenSet: true,
    apiConfigured: true,
  });
  const shown = JSON.stringify([web, settingRows({ kind: "ok", status: STATUS }, web)]);
  for (const secret of Object.values(SECRETS)) expect(shown).not.toContain(secret);
  expect(shown).not.toContain("db-password-xyz");
});

test("blank STATS_TOKEN counts as not set; rate limits follow the env", () => {
  const web = webSettings({ STATS_TOKEN: "  ", RATE_LIMIT_SUBMIT_PER_DAY: "7", RATE_LIMIT_SHARED_MULTIPLIER: "3" });
  expect(web.statsTokenSet).toBe(false);
  expect(web.limits.submitPerDay).toBe(7);
  expect(web.sharedMultiplier).toBe(3);
  expect(web.trustProxy).toBe(false);
});

test("issuer mismatch is called out", () => {
  const web = webSettings({ BETTER_AUTH_URL: "http://192.168.0.5:3000" });
  const row = settingRows({ kind: "ok", status: STATUS }, web).find((r) => r.name === "API's AUTH_ISSUER");
  expect(row?.value).toContain("does NOT match");
});

test("health: the API's codes in plain words", () => {
  const rows = healthRows({ kind: "ok", status: STATUS });
  expect(rows.map((r) => [r.part, r.state])).toEqual([
    ["Website", "ok"],
    ["API", "ok"],
    ["Database", "ok"],
    ["Fund prices", "warning"],
    ["AI summary", "ok"],
  ]);
});

test("health: fund prices say live, partly saved or saved", () => {
  const prices = (market_data: ApiStatus["checks"]["market_data"]) =>
    healthRows({ kind: "ok", status: { ...STATUS, checks: { ...STATUS.checks, market_data } } }).find(
      (r) => r.part === "Fund prices",
    );
  expect(prices("live")).toMatchObject({ state: "ok", detail: expect.stringMatching(/^Live from Yahoo/) });
  expect(prices("mixed")).toMatchObject({ state: "warning", detail: expect.stringMatching(/^Partly saved prices/) });
  expect(prices("snapshot")).toMatchObject({ state: "warning", detail: expect.stringMatching(/^Using saved prices/) });
  expect(prices("unknown")?.state).toBe("unknown");
});

test("health: when the API doesn't answer, the rest is unknown", () => {
  const rows = healthRows({ kind: "unreachable" });
  expect(rows.map((r) => r.state)).toEqual(["ok", "problem", "unknown", "unknown", "unknown"]);
});
