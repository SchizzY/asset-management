// A stand-in for the FastAPI service, for pages the Next server renders itself
// (the browser-side mocks in the specs can't reach those requests).
// Started by playwright.config.ts; answers only what the e2e tests need.
import { createServer } from "node:http";

const PORT = Number(process.env.MOCK_API_PORT ?? 8199);
const { API_KEY, STATS_TOKEN } = process.env;

const count = (value, n, pct) => ({ value, count: n, pct });
const STATS = {
  days: null,
  generatedAt: "2026-12-04T12:00:00Z",
  submissions: 12,
  funnel: [
    { step: "started", visits: 20, dropOffPct: null },
    { step: "part_a", visits: 16, dropOffPct: 20 },
    { step: "part_b", visits: 14, dropOffPct: 12.5 },
    { step: "part_c", visits: 13, dropOffPct: 7.1 },
    { step: "review", visits: 12, dropOffPct: 7.7 },
    { step: "submitted", visits: 10, dropOffPct: 16.7 },
  ],
  profiles: [count("balanced", 6, 50), count("conservative", 4, 33.3), count("growth", 2, 16.7)],
  bindingLimits: [count("loss_up_to_15", 5, 41.7), count(null, 4, 33.3), count("short_horizon", 3, 25)],
  summaries: {
    total: 10, shown: 7, rejected: 1, unavailable: 2,
    shownPct: 70, rejectedPct: 10, unavailablePct: 20,
  },
  summaryRejections: [count("unknown_number", 1, 100)],
  marketData: [count("live", 9, 75), count("snapshot", 3, 25)],
  submitFailures: [count("422", 2, 66.7), count("503", 1, 33.3)],
};
const EMPTY = {
  ...STATS,
  days: 7,
  submissions: 0,
  funnel: STATS.funnel.map((s) => ({ ...s, visits: 0, dropOffPct: null })),
  profiles: [], bindingLimits: [], summaryRejections: [], marketData: [], submitFailures: [],
  summaries: { total: 0, shown: 0, rejected: 0, unavailable: 0, shownPct: null, rejectedPct: null, unavailablePct: null },
};

const send = (res, status, body) => {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(body === undefined ? "" : JSON.stringify(body));
};

createServer((req, res) => {
  if (req.headers["x-api-key"] !== API_KEY) return send(res, 401, { detail: "key" });
  const url = new URL(req.url, "http://mock");
  if (req.method === "POST" && url.pathname === "/events") {
    req.resume();
    return send(res, 204);
  }
  if (req.method === "DELETE" && url.pathname === "/me/data-key") {
    // Erasing a customer: the web server must send their token.
    return send(res, req.headers.authorization?.startsWith("Bearer ey") ? 204 : 401);
  }
  if (req.method === "GET" && url.pathname === "/assessments") {
    // The account page's list: a new customer has none (the full-stack run fills one).
    return send(res, req.headers.authorization?.startsWith("Bearer ey") ? 200 : 401, []);
  }
  if (req.method === "GET" && url.pathname === "/stats") {
    if (req.headers["x-stats-token"] !== STATS_TOKEN) return send(res, 403, { detail: "token" });
    const days = url.searchParams.get("days");
    if (days === "30") return send(res, 500, { detail: "boom" }); // the error state
    return send(res, 200, days === "7" ? EMPTY : STATS); // 7: the empty state
  }
  send(res, 404, { detail: "Not found." });
}).listen(PORT, "127.0.0.1");
