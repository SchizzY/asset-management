// The browser's events route: what it lets through to the API, and what it refuses.

import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { POST } from "./route";

const VISIT = "6f1c2a0e-3b7d-4c4e-9a52-0d6b1f0f7e11";
const SITE = "http://localhost:3000";

function request(body: unknown, headers: Record<string, string> = {}): Request {
  const text = typeof body === "string" ? body : JSON.stringify(body);
  return new Request(`${SITE}/api/events`, {
    method: "POST",
    headers: {
      host: "localhost:3000",
      origin: SITE,
      "content-type": "application/json",
      ...headers,
    },
    body: text,
  });
}

let upstream: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.stubEnv("API_URL", "http://api.test");
  vi.stubEnv("API_KEY", "k".repeat(32));
  upstream = vi.fn(async () => new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", upstream);
  vi.spyOn(console, "warn").mockImplementation(() => {});
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("accepted events are forwarded with the API key", () => {
  test.each([
    { type: "questionnaire_started", visitId: VISIT },
    { type: "step_completed", visitId: VISIT, part: "A" },
    { type: "step_completed", visitId: VISIT, part: "C" },
    { type: "review_opened", visitId: VISIT },
  ])("$type $part", async (event) => {
    const res = await POST(request(event));
    expect(res.status).toBe(204);
    expect(upstream).toHaveBeenCalledOnce();
    const [url, init] = upstream.mock.calls[0];
    expect(url).toBe("http://api.test/events");
    expect(init.headers["X-API-Key"]).toBe("k".repeat(32));
    expect(JSON.parse(init.body)).toEqual(event);
  });
});

describe("refused before reaching the API", () => {
  test.each([
    ["a server-side type", { type: "submitted", visitId: VISIT }],
    ["an unknown type", { type: "answers", visitId: VISIT }],
    ["no visit id", { type: "questionnaire_started" }],
    ["a visit id that isn't a uuid", { type: "questionnaire_started", visitId: "abc" }],
    ["a step with no part", { type: "step_completed", visitId: VISIT }],
    ["a part that doesn't exist", { type: "step_completed", visitId: VISIT, part: "D" }],
    ["a part on another type", { type: "review_opened", visitId: VISIT, part: "A" }],
    ["any extra field", { type: "review_opened", visitId: VISIT, notes: "I need surgery" }],
    ["not JSON", "{type:"],
    ["an array", [{ type: "review_opened", visitId: VISIT }]],
  ])("%s → 422", async (_, body) => {
    expect((await POST(request(body))).status).toBe(422);
    expect(upstream).not.toHaveBeenCalled();
  });

  test("another site → 403", async () => {
    const event = { type: "review_opened", visitId: VISIT };
    expect((await POST(request(event, { origin: "https://evil.example" }))).status).toBe(403);
    const noOrigin = request(event);
    noOrigin.headers.delete("origin");
    expect((await POST(noOrigin)).status).toBe(403);
    expect(upstream).not.toHaveBeenCalled();
  });

  test("not JSON content → 415", async () => {
    const res = await POST(request({ type: "review_opened", visitId: VISIT }, { "content-type": "text/plain" }));
    expect(res.status).toBe(415);
  });

  test("over 1 KB → 413, whatever Content-Length says", async () => {
    const big = { type: "review_opened", visitId: VISIT, pad: "x".repeat(1100) };
    expect((await POST(request(big))).status).toBe(413);
    expect((await POST(request(big, { "content-length": "10" }))).status).toBe(413);
    expect(upstream).not.toHaveBeenCalled();
  });
});

describe("the browser never sees an upstream problem", () => {
  test("API down → still 204", async () => {
    upstream.mockRejectedValueOnce(new TypeError("fetch failed"));
    expect((await POST(request({ type: "review_opened", visitId: VISIT }))).status).toBe(204);
  });

  test("API error → still 204", async () => {
    upstream.mockResolvedValueOnce(new Response(null, { status: 503 }));
    expect((await POST(request({ type: "review_opened", visitId: VISIT }))).status).toBe(204);
  });

  test("not configured → 204, nothing sent", async () => {
    vi.stubEnv("API_URL", "");
    expect((await POST(request({ type: "review_opened", visitId: VISIT }))).status).toBe(204);
    expect(upstream).not.toHaveBeenCalled();
  });
});
