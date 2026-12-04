import { describe, expect, it } from "vitest";
import { CLIENT_IP_HEADER } from "@/lib/auth-options";
import { MAX_AUTH_BODY_BYTES, withClientIp } from "./client-ip";

const post = (headers: Record<string, string>) =>
  new Request("http://localhost/api/auth/sign-in/email", {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: JSON.stringify({ email: "a@example.com", password: "x" }),
  });

describe("withClientIp", () => {
  it("drops an address the browser made up", async () => {
    const req = await withClientIp(post({ [CLIENT_IP_HEADER]: "6.6.6.6", "x-forwarded-for": "6.6.6.6" }), {});
    expect(req!.headers.has(CLIENT_IP_HEADER)).toBe(false);
  });

  it("sets the proxy's address with TRUST_PROXY=1", async () => {
    const req = await withClientIp(
      post({ [CLIENT_IP_HEADER]: "6.6.6.6", "x-forwarded-for": "6.6.6.6, 198.51.100.2" }),
      { TRUST_PROXY: "1" },
    );
    expect(req!.headers.get(CLIENT_IP_HEADER)).toBe("198.51.100.2");
  });

  it("keeps the method and body", async () => {
    const req = await withClientIp(post({}), {});
    expect(req!.method).toBe("POST");
    expect(await req!.json()).toEqual({ email: "a@example.com", password: "x" });
  });

  it("refuses a body over the cap", async () => {
    const big = new Request("http://localhost/api/auth/sign-up/email", {
      method: "POST",
      body: "x".repeat(MAX_AUTH_BODY_BYTES + 1),
    });
    expect(await withClientIp(big, {})).toBeNull();
  });
});
