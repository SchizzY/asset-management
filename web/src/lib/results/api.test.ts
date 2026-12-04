// listAssessments: who it asks for, what it counts, and how it reports failures.

import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

const caller = vi.hoisted(() => ({ value: null as { userId: string; token: string } | null }));

vi.mock("next/headers", () => ({ headers: async () => new Headers() }));
vi.mock("next/server", () => ({ connection: async () => {} }));
vi.mock("@/lib/auth", () => ({
  apiCaller: async () => caller.value,
  apiHeaders: (apiKey: string, c: { token: string }) => ({
    "X-API-Key": apiKey,
    Authorization: `Bearer ${c.token}`,
  }),
}));

const { listAssessments, ResultUnavailable } = await import("./api");
const { LIMITS } = await import("@/lib/rate-limit");

const ITEM = {
  id: "6f1c2a0e-3b7d-4c4e-9a52-0d6b1f0f7e11",
  createdAt: "2026-12-04T10:00:00Z",
  profile: "balanced",
  scoringVersion: "scoring_v2",
  recommendationVersion: "recommendation_v1",
};

let upstream: ReturnType<typeof vi.fn>;
let user = 0;

beforeEach(() => {
  vi.stubEnv("API_URL", "http://api.test");
  vi.stubEnv("API_KEY", "k".repeat(32));
  // A new user each test, so the shared limiter starts from zero for them.
  caller.value = { userId: `user${++user}`, token: "tok" };
  upstream = vi.fn(async () => Response.json([ITEM]));
  vi.stubGlobal("fetch", upstream);
  vi.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("listAssessments", () => {
  test("asks the API for the signed-in user's list, with the key and their token", async () => {
    expect(await listAssessments()).toEqual({ kind: "found", items: [ITEM] });
    const [url, init] = upstream.mock.calls[0];
    expect(url).toBe("http://api.test/assessments");
    expect(init.headers).toEqual({ "X-API-Key": "k".repeat(32), Authorization: "Bearer tok" });
    expect(init.cache).toBe("no-store");
  });

  test("signed out: never calls the API", async () => {
    caller.value = null;
    expect(await listAssessments()).toEqual({ kind: "signed_out" });
    expect(upstream).not.toHaveBeenCalled();
  });

  test("counts against the results limit, per user", async () => {
    const max = LIMITS.results.windows[0].max;
    for (let i = 0; i < max; i++) expect((await listAssessments()).kind).toBe("found");
    expect(await listAssessments()).toEqual({ kind: "rate_limited" });
    expect(upstream).toHaveBeenCalledTimes(max);
    caller.value = { userId: `user${++user}`, token: "tok" };
    expect((await listAssessments()).kind).toBe("found"); // someone else isn't blocked
  });

  test.each([
    ["an error status", async () => new Response(null, { status: 503 })],
    ["no answer", async () => { throw new TypeError("fetch failed"); }],
  ])("%s is ResultUnavailable", async (_, answer) => {
    upstream.mockImplementation(answer);
    await expect(listAssessments()).rejects.toBeInstanceOf(ResultUnavailable);
  });

  test("not configured is ResultUnavailable, without calling anything", async () => {
    vi.stubEnv("API_KEY", "");
    await expect(listAssessments()).rejects.toBeInstanceOf(ResultUnavailable);
    expect(upstream).not.toHaveBeenCalled();
  });
});
