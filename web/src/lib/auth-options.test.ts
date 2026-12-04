import { afterEach, describe, expect, it, vi } from "vitest";

// Settings are read when the module loads, so each case imports it afresh.
async function ruleWith(env: Record<string, string>) {
  vi.resetModules();
  for (const [k, v] of Object.entries(env)) vi.stubEnv(k, v);
  const { authRateLimit, CLIENT_IP_HEADER } = await import("./auth-options");
  const request = (trusted: boolean) =>
    new Request("http://localhost/api/auth/sign-up/email", {
      headers: trusted ? { [CLIENT_IP_HEADER]: "203.0.113.7" } : {},
    });
  const signUp = { window: 10, max: 3 }; // Better Auth's own for /sign-up
  return {
    trusted: authRateLimit(request(true), signUp),
    shared: authRateLimit(request(false), signUp),
  };
}

afterEach(() => vi.unstubAllEnvs());

describe("Better Auth's sign-in and sign-up limit", () => {
  it("is Better Auth's per address, and times the shared multiplier when shared", async () => {
    const { trusted, shared } = await ruleWith({
      RATE_LIMIT_SHARED_MULTIPLIER: "",
      AUTH_RATE_LIMIT_TEST_MULTIPLIER: "",
    });
    expect(trusted).toEqual({ window: 10, max: 3 });
    expect(shared).toEqual({ window: 10, max: 30 });
  });

  it("is raised only when the test-only multiplier is set", async () => {
    const { trusted, shared } = await ruleWith({
      RATE_LIMIT_SHARED_MULTIPLIER: "",
      AUTH_RATE_LIMIT_TEST_MULTIPLIER: "50",
    });
    expect(trusted).toEqual({ window: 10, max: 150 });
    expect(shared).toEqual({ window: 10, max: 1500 });
  });

  it("ignores a multiplier that isn't a positive whole number", async () => {
    for (const bad of ["0", "-5", "2.5", "lots"]) {
      const { trusted } = await ruleWith({ AUTH_RATE_LIMIT_TEST_MULTIPLIER: bad });
      expect(trusted.max).toBe(3);
    }
  });
});
