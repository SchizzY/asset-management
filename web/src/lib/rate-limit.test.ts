import { describe, expect, it } from "vitest";
import {
  RateLimiter,
  SHARED_CLIENT,
  clientKey,
  limitsFromEnv,
  sharedLimit,
  rateLimitHeaders,
  tooManyRequests,
  withRateLimitHeaders,
  type Limit,
} from "./rate-limit";

const MINUTE = 60_000;
const DAY = 24 * 60 * MINUTE;

function clock(start = 1_000_000) {
  let t = start;
  return { now: () => t, advance: (ms: number) => (t += ms) };
}

const perMinute = (max: number): Limit => ({ name: "t", windows: [{ max, ms: MINUTE }] });

describe("RateLimiter", () => {
  it("allows up to the limit in a window, then refuses", () => {
    const c = clock();
    const rl = new RateLimiter(c.now);
    const seen = Array.from({ length: 4 }, () => rl.check(perMinute(3), "a"));
    expect(seen.map((d) => [d.ok, d.remaining])).toEqual([
      [true, 2],
      [true, 1],
      [true, 0],
      [false, 0],
    ]);
    expect(seen[3].retryAfterSeconds).toBe(60);
  });

  it("starts a fresh window once the old one ends", () => {
    const c = clock();
    const rl = new RateLimiter(c.now);
    for (let i = 0; i < 3; i++) rl.check(perMinute(3), "a");
    c.advance(MINUTE - 1);
    const blocked = rl.check(perMinute(3), "a");
    expect(blocked.ok).toBe(false);
    expect(blocked.retryAfterSeconds).toBe(1);
    c.advance(1);
    expect(rl.check(perMinute(3), "a")).toMatchObject({ ok: true, remaining: 2, resetSeconds: 60 });
  });

  it("refused requests don't count, so waiting always works", () => {
    const c = clock();
    const rl = new RateLimiter(c.now);
    const both: Limit = { name: "b", windows: [{ max: 2, ms: MINUTE }, { max: 3, ms: DAY }] };
    rl.check(both, "a");
    rl.check(both, "a");
    for (let i = 0; i < 10; i++) expect(rl.check(both, "a").ok).toBe(false);
    c.advance(MINUTE);
    // Only 2 of the 3 a day were used.
    expect(rl.check(both, "a")).toMatchObject({ ok: true, remaining: 0, limit: 3 });
    const d = rl.check(both, "a");
    expect(d.ok).toBe(false);
    expect(d.retryAfterSeconds).toBe((DAY - MINUTE) / 1000);
  });

  it("reports the tightest window", () => {
    const rl = new RateLimiter(clock().now);
    const both: Limit = { name: "b", windows: [{ max: 10, ms: MINUTE }, { max: 50, ms: DAY }] };
    expect(rl.check(both, "a")).toMatchObject({ limit: 10, remaining: 9, resetSeconds: 60 });
  });

  it("keeps clients and limits apart", () => {
    const rl = new RateLimiter(clock().now);
    expect(rl.check(perMinute(1), "a").ok).toBe(true);
    expect(rl.check(perMinute(1), "a").ok).toBe(false);
    expect(rl.check(perMinute(1), "b").ok).toBe(true);
    expect(rl.check({ name: "other", windows: [{ max: 1, ms: MINUTE }] }, "a").ok).toBe(true);
  });

  it("sweeps out expired counters", () => {
    const c = clock();
    const rl = new RateLimiter(c.now);
    for (let i = 0; i < 100; i++) rl.check(perMinute(5), `client-${i}`);
    expect(rl.size).toBe(100);
    c.advance(MINUTE);
    rl.check(perMinute(5), "new");
    expect(rl.size).toBe(1);
  });

  it("keeps counters whose window hasn't ended", () => {
    const c = clock();
    const rl = new RateLimiter(c.now);
    rl.check({ name: "day", windows: [{ max: 5, ms: DAY }] }, "a");
    c.advance(2 * MINUTE);
    rl.check(perMinute(5), "b");
    expect(rl.size).toBe(2);
  });
});

describe("limitsFromEnv", () => {
  it("uses the defaults", () => {
    const l = limitsFromEnv({});
    expect(l.submit.windows.map((w) => w.max)).toEqual([10, 50]);
    expect(l.results.windows[0].max).toBe(60);
    expect(l.events.windows[0].max).toBe(120);
  });

  it("takes overrides and ignores nonsense", () => {
    const l = limitsFromEnv({
      RATE_LIMIT_SUBMIT_PER_MINUTE: "3",
      RATE_LIMIT_SUBMIT_PER_DAY: "0",
      RATE_LIMIT_RESULTS_PER_MINUTE: "abc",
      RATE_LIMIT_EVENTS_PER_MINUTE: "500",
    });
    expect(l.submit.windows.map((w) => w.max)).toEqual([3, 50]);
    expect(l.results.windows[0].max).toBe(60);
    expect(l.events.windows[0].max).toBe(500);
  });
});

describe("sharedLimit", () => {
  it("keeps only the per-minute windows, scaled up", () => {
    const { submit, results } = limitsFromEnv({});
    expect(sharedLimit(submit, 10)).toEqual({ name: "submit", windows: [{ max: 100, ms: MINUTE }] });
    expect(sharedLimit(results, 10).windows).toEqual([{ max: 600, ms: MINUTE }]);
  });

  it("never hits a daily cap", () => {
    const c = clock();
    const rl = new RateLimiter(c.now);
    const shared = sharedLimit(limitsFromEnv({}).submit, 10);
    for (let minute = 0; minute < 3; minute++) {
      for (let i = 0; i < 100; i++) expect(rl.check(shared, SHARED_CLIENT).ok).toBe(true);
      expect(rl.check(shared, SHARED_CLIENT).ok).toBe(false);
      c.advance(MINUTE);
    }
  });
});

describe("clientKey", () => {
  const h = (xff?: string) => new Headers(xff === undefined ? {} : { "x-forwarded-for": xff });
  const trusted = { env: { TRUST_PROXY: "1" } };

  it("without TRUST_PROXY, ignores X-Forwarded-For and shares one bucket", () => {
    expect(clientKey(h("203.0.113.7"), { env: {} })).toBe(SHARED_CLIENT);
    expect(clientKey(h("203.0.113.7"), { env: { TRUST_PROXY: "true" } })).toBe(SHARED_CLIENT);
  });

  it("with TRUST_PROXY=1, uses the right-most hop (the one our proxy added)", () => {
    expect(clientKey(h("203.0.113.7"), trusted)).toBe("ip:203.0.113.7");
    expect(clientKey(h("6.6.6.6, 10.0.0.1 , 198.51.100.2"), trusted)).toBe("ip:198.51.100.2");
    expect(clientKey(h("2001:DB8::1"), trusted)).toBe("ip:2001:db8::1");
  });

  it("with TRUST_PROXY=1, uses the address a proxy that overwrites the header set", () => {
    expect(clientKey(h(" 198.51.100.2 "), trusted)).toBe("ip:198.51.100.2");
  });

  it("with TRUST_PROXY=1, falls back to the shared bucket when the hop is missing or not an IP", () => {
    expect(clientKey(h(), trusted)).toBe(SHARED_CLIENT);
    expect(clientKey(h("1.2.3.4, "), trusted)).toBe(SHARED_CLIENT);
    expect(clientKey(h("unknown"), trusted)).toBe(SHARED_CLIENT);
  });

  it("prefers a signed-in user id", () => {
    expect(clientKey(h("203.0.113.7"), { userId: "u1", ...trusted })).toBe("user:u1");
  });
});

describe("headers", () => {
  const blocked = { ok: false, limit: 10, remaining: 0, resetSeconds: 42, retryAfterSeconds: 42 };

  it("sends RateLimit-* always and Retry-After only when refused", () => {
    expect(rateLimitHeaders({ ...blocked, ok: true, remaining: 3, retryAfterSeconds: 0 })).toEqual({
      "RateLimit-Limit": "10",
      "RateLimit-Remaining": "3",
      "RateLimit-Reset": "42",
    });
    expect(rateLimitHeaders(blocked)["Retry-After"]).toBe("42");
  });

  it("builds a 429 with all the headers", async () => {
    const res = tooManyRequests(blocked);
    expect(res.status).toBe(429);
    expect(Object.fromEntries(res.headers)).toMatchObject({
      "retry-after": "42",
      "ratelimit-limit": "10",
      "ratelimit-remaining": "0",
      "ratelimit-reset": "42",
    });
    expect((await res.json()).detail).toMatch(/Too many requests/);
  });

  it("adds the headers to a successful response", () => {
    const res = withRateLimitHeaders(new Response("{}", { status: 201 }), { ...blocked, ok: true });
    expect(res.headers.get("ratelimit-remaining")).toBe("0");
    expect(res.headers.has("retry-after")).toBe(false);
  });
});
