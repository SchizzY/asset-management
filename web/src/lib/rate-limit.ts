// In-memory rate limits for the Next server, the only thing the browser talks to.
//
// Fixed windows: each (route, client) pair gets a counter that resets when its
// window ends. Counters live in this process's memory, so they are per Next
// instance and reset on restart. That's fine for one instance and ~50 users;
// running several instances would need a shared store (Redis, Postgres) instead.
// Expired counters are swept out as requests come in, so memory stays bounded by
// the number of clients seen within the longest window.

import { isIP } from "node:net";

export type Window = { max: number; ms: number };
/** A named set of windows that must all have room, e.g. 10 a minute and 50 a day. */
export type Limit = { name: string; windows: Window[] };

export type Decision = {
  ok: boolean;
  /** The tightest window: the one with the fewest requests left. */
  limit: number;
  remaining: number;
  /** Seconds until that window resets. */
  resetSeconds: number;
  /** Seconds until a blocked request could succeed (0 when ok). */
  retryAfterSeconds: number;
};

const MINUTE = 60_000;
const DAY = 24 * 60 * MINUTE;
const SWEEP_EVERY_MS = MINUTE;

type Counter = { count: number; resetAt: number };

export class RateLimiter {
  private counters = new Map<string, Counter>();
  private lastSweep: number;

  constructor(private now: () => number = Date.now) {
    this.lastSweep = now();
  }

  /** Counts one request from `client` against `limit`, unless a window is already full
   * (a refused request doesn't count, so waiting out the window always works). */
  check(limit: Limit, client: string): Decision {
    const now = this.now();
    this.sweep(now);

    const live = limit.windows.map((w, i) => {
      const key = `${limit.name}|${i}|${client}`;
      let c = this.counters.get(key);
      if (!c || c.resetAt <= now) c = { count: 0, resetAt: now + w.ms };
      return { w, key, c };
    });

    const full = live.filter(({ w, c }) => c.count >= w.max);
    if (full.length === 0) {
      for (const { key, c } of live) {
        c.count += 1;
        this.counters.set(key, c);
      }
    }

    const tightest = live.reduce((a, b) => {
      const left = (x: typeof a) => x.w.max - x.c.count;
      return left(b) < left(a) || (left(b) === left(a) && b.c.resetAt > a.c.resetAt) ? b : a;
    });
    const secondsUntil = (t: number) => Math.max(1, Math.ceil((t - now) / 1000));
    return {
      ok: full.length === 0,
      limit: tightest.w.max,
      remaining: Math.max(0, tightest.w.max - tightest.c.count),
      resetSeconds: secondsUntil(tightest.c.resetAt),
      retryAfterSeconds: full.length ? secondsUntil(Math.max(...full.map(({ c }) => c.resetAt))) : 0,
    };
  }

  /** How many counters are held (for tests). */
  get size() {
    return this.counters.size;
  }

  private sweep(now: number) {
    if (now - this.lastSweep < SWEEP_EVERY_MS) return;
    this.lastSweep = now;
    for (const [key, c] of this.counters) if (c.resetAt <= now) this.counters.delete(key);
  }
}

// ---------- limits ----------

type Env = Record<string, string | undefined>;

export function positiveInt(value: string | undefined, fallback: number): number {
  const n = Number(value);
  return Number.isInteger(n) && n > 0 ? n : fallback;
}

export function limitsFromEnv(env: Env = process.env) {
  return {
    /** POST /api/assessments: each one runs the scorer and writes a row. */
    submit: {
      name: "submit",
      windows: [
        { max: positiveInt(env.RATE_LIMIT_SUBMIT_PER_MINUTE, 10), ms: MINUTE },
        { max: positiveInt(env.RATE_LIMIT_SUBMIT_PER_DAY, 50), ms: DAY },
      ],
    },
    /** Opening a result: each one asks the API for the result and fund figures. */
    results: {
      name: "results",
      windows: [{ max: positiveInt(env.RATE_LIMIT_RESULTS_PER_MINUTE, 60), ms: MINUTE }],
    },
    /** POST /api/events (added by CAP-23). */
    events: {
      name: "events",
      windows: [{ max: positiveInt(env.RATE_LIMIT_EVENTS_PER_MINUTE, 120), ms: MINUTE }],
    },
  } satisfies Record<string, Limit>;
}

export const LIMITS = limitsFromEnv();

/**
 * The limit for the shared bucket, which every visitor counts against when we
 * can't tell them apart: only the per-minute windows, `multiplier` times larger.
 * The daily cap is dropped so one busy visitor can't lock everyone out for a day.
 */
export function sharedLimit(limit: Limit, multiplier: number): Limit {
  return {
    name: limit.name,
    windows: limit.windows
      .filter((w) => w.ms <= MINUTE)
      .map((w) => ({ max: w.max * multiplier, ms: w.ms })),
  };
}

const SHARED_MULTIPLIER = positiveInt(process.env.RATE_LIMIT_SHARED_MULTIPLIER, 10);

/** One limiter for the whole server process. */
export const limiter = new RateLimiter();

let warnedShared = false;

/** Counts one request from `client` against `limit`, using the shared-bucket limit when needed. */
export function check(limit: Limit, client: string): Decision {
  if (client !== SHARED_CLIENT) return limiter.check(limit, client);
  if (!warnedShared) {
    warnedShared = true;
    console.warn("Rate limits are shared by all visitors; set TRUST_PROXY=1 behind a proxy.");
  }
  return limiter.check(sharedLimit(limit, SHARED_MULTIPLIER), client);
}

// ---------- who the client is ----------

/** Everyone whose address we can't trust shares this one bucket. */
export const SHARED_CLIENT = "shared";

/**
 * The key a request is counted under.
 *
 * - A signed-in user (once accounts exist) is counted by their id, wherever they
 *   connect from.
 * - Otherwise, with TRUST_PROXY=1, by the right-most X-Forwarded-For entry: the
 *   address our own reverse proxy saw and appended. Entries to its left come from
 *   the client and can be anything.
 * - Without TRUST_PROXY, Next 16 gives route handlers and pages no socket
 *   address. `next start` fills X-Forwarded-For with it only when the request
 *   didn't already carry one, so a client can set it to anything. Nothing the
 *   server sees is reliable, so everyone shares one bucket (see `sharedLimit`).
 */
export function clientKey(
  headers: Headers,
  { userId, env = process.env }: { userId?: string; env?: Env } = {},
): string {
  if (userId) return `user:${userId}`;
  const ip = trustedClientIp(headers, env);
  return ip ? `ip:${ip}` : SHARED_CLIENT;
}

/** The caller's address when we can trust it (TRUST_PROXY=1, see clientKey), else null. */
export function trustedClientIp(headers: Headers, env: Env = process.env): string | null {
  if (env.TRUST_PROXY !== "1") return null;
  const hop = headers.get("x-forwarded-for")?.split(",").at(-1)?.trim().toLowerCase();
  return hop && isIP(hop) ? hop : null;
}

// ---------- HTTP ----------

/** RateLimit-* headers, sent on every response from a limited route (plus Retry-After on a 429). */
export function rateLimitHeaders(d: Decision): Record<string, string> {
  const h: Record<string, string> = {
    "RateLimit-Limit": String(d.limit),
    "RateLimit-Remaining": String(d.remaining),
    "RateLimit-Reset": String(d.resetSeconds),
  };
  if (!d.ok) h["Retry-After"] = String(d.retryAfterSeconds);
  return h;
}

export function tooManyRequests(d: Decision): Response {
  return Response.json(
    { detail: "Too many requests. Please wait a minute and try again." },
    { status: 429, headers: rateLimitHeaders(d) },
  );
}

/** Adds the RateLimit-* headers to `res` and returns it. */
export function withRateLimitHeaders(res: Response, d: Decision): Response {
  for (const [k, v] of Object.entries(rateLimitHeaders(d))) res.headers.set(k, v);
  return res;
}

/**
 * The check for a route handler: a 429 to return, or the decision to put on the
 * response. For /api/events (CAP-23):
 *
 *   const limited = checkRequest(LIMITS.events, request);
 *   if (limited instanceof Response) return limited;
 *   ...
 *   return withRateLimitHeaders(response, limited);
 */
export function checkRequest(limit: Limit, request: Request, userId?: string): Response | Decision {
  const d = check(limit, clientKey(request.headers, { userId }));
  return d.ok ? d : tooManyRequests(d);
}
