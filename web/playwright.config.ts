import { defineConfig } from "@playwright/test";

/**
 * Browser tests for the questionnaire and results. The API is mocked inside each
 * test, so only the Next app needs to be running. The one "full stack" test talks
 * to the real API and database instead; it runs only with E2E_FULL_STACK=1.
 *
 *   pnpm build && pnpm test:e2e         starts `next start` on :3000 and uses a local browser
 *                                       (install one with `pnpm exec playwright install chromium`)
 *
 * Pages the Next server renders itself (/stats) read from e2e/mock-api.mjs, which is
 * started here too; the full-stack run talks to the real API instead.
 *
 * A browser on another machine works too:
 *   PW_WS_ENDPOINT=ws://<host>:3333/ PW_CHANNEL=chrome E2E_BASE_URL=http://<this-host>:3100 pnpm test:e2e
 * (on that machine: `npx playwright@<same version> run-server --port 3333`)
 */
const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:3000";

// Shared with e2e/stats.spec.ts.
export const E2E_STATS_TOKEN = "e2e-stats-token-" + "x".repeat(32);
const MOCK_API = { API_KEY: "e2e-api-key-" + "x".repeat(32), STATS_TOKEN: E2E_STATS_TOKEN };

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  reporter: "list",
  use: {
    baseURL,
    channel: process.env.PW_CHANNEL,
    connectOptions: process.env.PW_WS_ENDPOINT ? { wsEndpoint: process.env.PW_WS_ENDPOINT } : undefined,
  },
  webServer: process.env.E2E_BASE_URL
    ? undefined
    : process.env.E2E_FULL_STACK
      ? { command: "pnpm start -p 3000", url: baseURL, reuseExistingServer: !process.env.CI }
      : [
          { command: "node e2e/mock-api.mjs", port: 8199, env: MOCK_API },
          {
            command: "pnpm start -p 3000",
            url: baseURL,
            reuseExistingServer: !process.env.CI,
            env: { ...MOCK_API, API_URL: "http://127.0.0.1:8199" },
          },
        ],
});
