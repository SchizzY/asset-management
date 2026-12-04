import { defineConfig } from "@playwright/test";

/**
 * Browser tests for the questionnaire and results. The API is mocked inside each
 * test, so only the Next app needs to be running. The one "full stack" test talks
 * to the real API and database instead; it runs only with E2E_FULL_STACK=1.
 *
 *   pnpm build && pnpm test:e2e         starts `next start` on :3000 and uses a local browser
 *                                       (install one with `pnpm exec playwright install chromium`)
 *
 * A browser on another machine works too:
 *   PW_WS_ENDPOINT=ws://<host>:3333/ PW_CHANNEL=chrome E2E_BASE_URL=http://<this-host>:3100 pnpm test:e2e
 * (on that machine: `npx playwright@<same version> run-server --port 3333`)
 */
const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:3000";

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
    : { command: "pnpm start -p 3000", url: baseURL, reuseExistingServer: !process.env.CI },
});
