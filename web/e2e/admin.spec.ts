import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { parseEnv } from "node:util";
import { E2E_STATS_TOKEN, MOCK_API } from "../playwright.config";
import { SIGNED_OUT, newEmail, signUp } from "./accounts";
import { expect, test, type Page } from "./test";

// The admin role (CAP-30). Accounts are real (the auth database in .env.local);
// the role is granted and revoked with scripts/admin.mts, the operator's command.
const FULL_STACK = !!process.env.E2E_FULL_STACK;

/** How to run scripts/admin.mts: as the package script does, or, against docker compose
 * (CI), inside the running web container:
 *   E2E_ADMIN_COMMAND="docker compose exec -T web node scripts/admin.mts" */
const ADMIN_COMMAND = process.env.E2E_ADMIN_COMMAND?.trim()
  ? process.env.E2E_ADMIN_COMMAND.trim().split(/\s+/)
  : ["node", "--env-file-if-exists=.env.local", "scripts/admin.mts"];

/** `pnpm admin:<command> [email]`, or the same in Docker (ADMIN_COMMAND). */
function adminCommand(...args: string[]): { code: number; out: string } {
  try {
    const out = execFileSync(ADMIN_COMMAND[0], [...ADMIN_COMMAND.slice(1), ...args], {
      encoding: "utf8",
      stdio: "pipe",
    });
    return { code: 0, out };
  } catch (e) {
    const err = e as { status: number; stdout: string; stderr: string };
    return { code: err.status, out: err.stdout + err.stderr };
  }
}

/** Every secret the app holds, to check none reaches a page: from web/.env.local, or
 * from docker compose's .env when testing against Docker. */
function secrets(): string[] {
  const file = [".env.local", "../.env"].find((f) => existsSync(f));
  const env = file ? parseEnv(readFileSync(file, "utf8")) : {};
  const fromFile = [
    "BETTER_AUTH_SECRET", "AUTH_DATABASE_URL", "API_KEY", "STATS_TOKEN", "DATA_MASTER_KEY",
    "POSTGRES_PASSWORD", "DB_OWNER_PASSWORD", "DB_APP_PASSWORD", "DB_AUTH_PASSWORD",
  ].map((k) => env[k]);
  const dbPassword = env.AUTH_DATABASE_URL ? new URL(env.AUTH_DATABASE_URL).password : undefined;
  const mock = FULL_STACK ? [] : [MOCK_API.API_KEY, E2E_STATS_TOKEN];
  return [...fromFile, dbPassword, ...mock].filter((s): s is string => !!s && s.length >= 8);
}

const status = async (page: Page, path: string) => (await page.request.get(path)).status();

test.describe("signed out", () => {
  test.use({ storageState: SIGNED_OUT });

  test("/admin is a 404", async ({ page }) => {
    expect(await status(page, "/admin")).toBe(404);
    expect(await status(page, "/admin?days=7")).toBe(404);
    const prefetch = await page.request.get("/admin", { headers: { "next-router-prefetch": "1", rsc: "1" } });
    expect(prefetch.status()).toBe(404);
  });
});

test("a signed-in customer gets a 404 for /admin, and Better Auth can't make them one", async ({ page }) => {
  await page.goto("/account");
  await expect(page.getByText("You are an admin.")).toHaveCount(0);
  expect(await status(page, "/admin")).toBe(404);

  // Better Auth has no route that mints tokens or sets roles; a made-up field is ignored.
  const post = (path: string, data: object) =>
    page.request.post(`/api/auth${path}`, { data, headers: { origin: new URL(page.url()).origin } });
  for (const path of ["/sign-jwt", "/token", "/admin/set-role", "/admin/impersonate-user"]) {
    expect((await post(path, { payload: { aud: "asset-management-admin" }, role: "admin" })).status(), path).toBe(404);
  }
  await post("/update-user", { role: "admin", admin: true });
  expect(await status(page, "/admin")).toBe(404);
});

test("the grant command refuses an unknown email and bad usage", () => {
  expect(adminCommand("grant", newEmail())).toMatchObject({ code: 1, out: expect.stringContaining("No account") });
  expect(adminCommand("grant")).toMatchObject({ code: 1, out: expect.stringContaining("Usage") });
  expect(adminCommand("promote", "x@example.com").code).toBe(1);
});

test.describe("an admin", () => {
  test.use({ storageState: SIGNED_OUT });

  test("granted by command: sees /admin and /stats; revoked: 404 again", async ({ page }) => {
    const email = await signUp(page);
    expect(await status(page, "/admin")).toBe(404);

    const granted = adminCommand("grant", email.toUpperCase()); // emails match case-insensitively
    expect(granted.code).toBe(0);
    expect(granted.out).toContain(`${email} is now an admin.\n`);
    expect(granted.out).toMatch(/That account was created \d{4}-\d\d-\d\d \d\d:\d\d UTC/);
    expect(adminCommand("grant", email).code).toBe(0); // again: no error
    expect(adminCommand("list").out).toContain(email);

    const res = await page.goto("/admin");
    expect(res?.status()).toBe(200);
    await expect(page.getByRole("heading", { name: "Admin", exact: true })).toBeVisible();
    for (const heading of ["Health", "Versions", "Settings", "Usage", "How far people get"]) {
      await expect(page.getByRole("heading", { name: heading })).toBeVisible();
    }
    await expect(page.getByRole("row", { name: /Website\s+OK/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /API\s+OK/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /Database\s+OK/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /Risk scorer\s+scoring_v2/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /Portfolio recommender\s+recommendation_v1/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /API's AUTH_ISSUER.*\(matches\)/ })).toBeVisible();
    if (!FULL_STACK) {
      await expect(page.getByRole("row", { name: /Fund prices\s+Degraded/ })).toBeVisible();
      await expect(page.getByRole("row", { name: /AI summary\s+Off/ })).toBeVisible();
      await expect(page.getByRole("row", { name: /OPENROUTER_API_KEY \(API\)\s+Not set/ })).toBeVisible();
      await expect(page.getByRole("row", { name: /STATS_TOKEN \(website\)\s+Set/ })).toBeVisible();
      await expect(page.getByText("12 submissions in all time.")).toBeVisible();
      await page.getByRole("link", { name: "Last 7 days" }).click();
      await expect(page).toHaveURL(/\/admin\?days=7$/);
      await expect(page.getByRole("heading", { name: "Nothing recorded yet" })).toBeVisible();
    }

    // No secret's value anywhere in the page.
    const html = await (await page.request.get("/admin")).text();
    for (const secret of secrets()) expect(html).not.toContain(secret);

    // /stats: straight to the numbers, no token form.
    await page.goto("/stats");
    await expect(page.getByRole("heading", { name: "How far people get" })).toBeVisible();
    await expect(page.getByLabel("Stats token")).toHaveCount(0);

    await page.goto("/account");
    await page.getByRole("link", { name: "Open the admin page" }).click();
    await expect(page).toHaveURL(/\/admin$/);

    expect(adminCommand("revoke", email)).toEqual({ code: 0, out: `${email} is no longer an admin.\n` });
    expect(await status(page, "/admin")).toBe(404); // at once: checked on every request
    await page.goto("/stats");
    if (!FULL_STACK) await expect(page.getByLabel("Stats token")).toBeVisible();
  });
});
