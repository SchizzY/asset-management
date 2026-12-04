import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// connection() needs a live Next request; outside one it has nothing to wait for.
vi.mock("next/server", () => ({ connection: async () => {} }));

const { GET } = await import("./route");

const API_URL = "http://api.internal:8001";
const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubEnv("API_URL", API_URL);
  vi.stubEnv("API_KEY", "web-secret-key-".padEnd(40, "x"));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  fetchMock.mockReset();
});

async function health() {
  const res = await GET();
  const text = await res.text();
  return { res, text, body: JSON.parse(text) };
}

const apiSays = (status: string, code = 200) =>
  fetchMock.mockResolvedValue(Response.json({ status, checks: {} }, { status: code }));

describe("GET /api/health", () => {
  it("reports ok when the API is ok", async () => {
    apiSays("ok");
    const { res, body } = await health();
    expect(res.status).toBe(200);
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(body).toEqual({ status: "ok", checks: { web: "ok", api: "ok" } });
  });

  it("calls the API's /health without the key, with a timeout", async () => {
    apiSays("ok");
    await health();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`${API_URL}/health`);
    expect(init?.signal).toBeInstanceOf(AbortSignal);
    expect(JSON.stringify(init?.headers ?? {})).not.toContain("web-secret-key");
  });

  it.each([
    ["degraded", 200],
    ["down", 503],
  ])("passes the API's %s through as degraded, still 200", async (status, code) => {
    apiSays(status, code);
    const { res, body } = await health();
    expect(res.status).toBe(200);
    expect(body).toEqual({ status: "degraded", checks: { web: "ok", api: status } });
  });

  it("reports unreachable when the API can't be reached", async () => {
    fetchMock.mockRejectedValue(new TypeError(`fetch failed: connect ECONNREFUSED ${API_URL}`));
    const { res, body, text } = await health();
    expect(res.status).toBe(200);
    expect(body).toEqual({ status: "degraded", checks: { web: "ok", api: "unreachable" } });
    for (const leak of ["api.internal", "8001", "ECONNREFUSED", "fetch failed", "http"]) {
      expect(text).not.toContain(leak);
    }
  });

  it("reports unreachable on a timeout", async () => {
    fetchMock.mockRejectedValue(new DOMException("The operation timed out.", "TimeoutError"));
    expect((await health()).body.checks.api).toBe("unreachable");
  });

  it("reports unreachable when something else answers", async () => {
    fetchMock.mockResolvedValue(new Response("<html>proxy error at api.internal</html>", { status: 502 }));
    const { body, text } = await health();
    expect(body.checks.api).toBe("unreachable");
    expect(text).not.toContain("api.internal");
  });

  it("never echoes unexpected fields from the API", async () => {
    fetchMock.mockResolvedValue(
      Response.json({ status: "postgres at db.internal is on fire", version: "1.2.3" }),
    );
    const { body, text } = await health();
    expect(body.checks.api).toBe("unreachable");
    expect(text).not.toMatch(/db\.internal|1\.2\.3|version/);
  });

  it("reports not_configured without API_URL, and calls nothing", async () => {
    vi.stubEnv("API_URL", "");
    const { body } = await health();
    expect(body).toEqual({ status: "degraded", checks: { web: "ok", api: "not_configured" } });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
