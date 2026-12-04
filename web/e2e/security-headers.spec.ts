import { expect, test } from "./test";
import { CREATED } from "./fixtures";

// Run against `pnpm build && pnpm start` (production), as the e2e suite does.
const PAGES = ["/", "/questionnaire", `/assessments/${CREATED.id}`];

for (const path of PAGES) {
  test(`security headers on ${path}`, async ({ page }) => {
    const response = await page.goto(path);
    const headers = response!.headers();

    expect(headers["x-frame-options"]).toBe("DENY");
    expect(headers["x-content-type-options"]).toBe("nosniff");
    expect(headers["referrer-policy"]).toBe("strict-origin-when-cross-origin");
    expect(headers["permissions-policy"]).toContain("camera=()");
    expect(headers["permissions-policy"]).toContain("microphone=()");
    expect(headers["permissions-policy"]).toContain("geolocation=()");
    expect(headers["strict-transport-security"]).toMatch(/^max-age=\d+/);

    const csp = Object.fromEntries(
      headers["content-security-policy"].split(";").map((d) => {
        const [name, ...values] = d.trim().split(/\s+/);
        return [name, values.join(" ")];
      }),
    );
    const nonce = csp["script-src"].match(/'nonce-([^']+)'/)?.[1];
    expect(nonce).toBeTruthy();
    expect(csp["script-src"]).toBe(`'self' 'nonce-${nonce}' 'strict-dynamic'`); // no unsafe-eval/inline
    expect(csp).toMatchObject({
      "default-src": "'self'",
      "connect-src": "'self'",
      "object-src": "'none'",
      "base-uri": "'self'",
      "form-action": "'self'",
      "frame-ancestors": "'none'",
    });

    // Every script in the server's HTML carries this response's nonce, so none is
    // blocked. (Chunks loaded later are trusted through 'strict-dynamic'.)
    const html = await response!.text();
    const scriptTags = html.match(/<script\b[^>]*>/g) ?? [];
    expect(scriptTags.length).toBeGreaterThan(0);
    for (const tag of scriptTags) expect(tag).toContain(`nonce="${nonce}"`);
  });
}

test("each response gets a fresh nonce", async ({ request }) => {
  const csp = async () => (await request.get("/")).headers()["content-security-policy"];
  expect(await csp()).not.toBe(await csp());
});
