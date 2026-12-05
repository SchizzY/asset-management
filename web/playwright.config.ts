import { defineConfig } from "@playwright/test";

/**
 * Browser tests for the questionnaire and results. The API is mocked inside each
 * test, so only the Next app needs to be running. The one "full stack" test talks
 * to the real API and database instead; it runs only with E2E_FULL_STACK=1.
 *
 *   pnpm build && pnpm test:e2e         starts `next start` on :3000 (E2E_PORT to change it) and
 *                                       uses a local browser (`pnpm exec playwright install chromium`).
 *                                       Needs the auth database (AUTH_DATABASE_URL in .env.local).
 *
 * Pages the Next server renders itself (/stats) read from e2e/mock-api.mjs, which is
 * started here too; the full-stack run talks to the real API instead.
 *
 * A browser on another machine works too:
 *   PW_WS_ENDPOINT=ws://<host>:3333/ PW_CHANNEL=chrome E2E_BASE_URL=http://<this-host>:3100 pnpm test:e2e
 * (on that machine: `npx playwright@<same version> run-server --port 3333`)
 */
const port = Number(process.env.E2E_PORT ?? 3000);
const baseURL = process.env.E2E_BASE_URL ?? `http://localhost:${port}`;

// Submitting and opening results needs an account. e2e/auth.setup.ts signs up one
// user per run (against the auth database in .env.local, AUTH_DATABASE_URL) and the
// tests reuse its cookies. BETTER_AUTH_URL there must be this baseURL.
export const AUTH_FILE = "e2e/.auth/user.json";

// Shared with e2e/stats.spec.ts.
export const E2E_STATS_TOKEN = "e2e-stats-token-" + "x".repeat(32);
export const MOCK_API = { API_KEY: "e2e-api-key-" + "x".repeat(32), STATS_TOKEN: E2E_STATS_TOKEN };

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  // A test.only left in by mistake fails the CI run instead of skipping everything else.
  forbidOnly: !!process.env.CI,
  // CI also keeps an HTML report, uploaded when the run fails.
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  projects: [
    { name: "setup", testMatch: /auth\.setup\.ts/ },
    { name: "app", dependencies: ["setup"], use: { storageState: AUTH_FILE } },
  ],
  use: {
    baseURL,
    trace: process.env.CI ? "retain-on-failure" : "off",
    channel: process.env.PW_CHANNEL,
    connectOptions: process.env.PW_WS_ENDPOINT ? { wsEndpoint: process.env.PW_WS_ENDPOINT } : undefined,
  },
  webServer: process.env.E2E_BASE_URL
    ? undefined
    : process.env.E2E_FULL_STACK
      ? { command: `pnpm start -p ${port}`, url: baseURL, reuseExistingServer: !process.env.CI }
      : [
          { command: "node e2e/mock-api.mjs", port: 8199, env: { ...MOCK_API, AUTH_ISSUER: baseURL } },
          {
            command: `pnpm start -p ${port}`,
            url: baseURL,
            reuseExistingServer: !process.env.CI,
            env: { ...MOCK_API, API_URL: "http://127.0.0.1:8199" },
          },
        ],
});
