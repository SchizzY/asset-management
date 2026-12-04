import { expect, test } from "@playwright/test";
import { E2E_STATS_TOKEN } from "../playwright.config";
import { DRAFT, mockApi, seedDraft } from "./fixtures";

// The page reads the stats from e2e/mock-api.mjs, through the Next server.
test.describe("the /stats page", () => {
  test.skip(!!process.env.E2E_FULL_STACK, "uses the mock API");

  test("asks for the token, then shows the numbers in plain words", async ({ page }) => {
    await page.goto("/stats");
    await expect(page.getByRole("heading", { name: "How Asset Management is being used" })).toBeVisible();

    await page.getByLabel("Stats token").fill("not-the-token");
    await page.getByRole("button", { name: "Show the numbers" }).click();
    await expect(page.getByText("That token isn't right")).toBeVisible();

    await page.getByLabel("Stats token").fill(E2E_STATS_TOKEN);
    await page.getByRole("button", { name: "Show the numbers" }).click();
    await expect(page.getByRole("heading", { name: "How far people get" })).toBeVisible();
    await expect(page.getByText("12 submissions in all time.")).toBeVisible();
    await expect(page.getByRole("row", { name: /Opened the questionnaire\s+20/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /Accepts at most a 15% loss\s+5\s+41.7%/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /Database unavailable \(503\)\s+1/ })).toBeVisible();
    for (const heading of [
      "Which risk profiles people get",
      "What most often holds a profile back",
      "The “In plain words” AI summary",
      "Fund prices: live or saved",
      "Submissions that failed",
    ]) {
      await expect(page.getByRole("heading", { name: heading })).toBeVisible();
    }

    // The token lives in an httpOnly cookie for /stats only: scripts can't read it.
    const [cookie] = (await page.context().cookies()).filter((c) => c.name === "asset_management_stats");
    expect(cookie).toMatchObject({ httpOnly: true, sameSite: "Strict", path: "/stats" });
    expect(await page.evaluate(() => document.cookie)).not.toContain("asset_management_stats");

    await page.getByRole("link", { name: "Last 7 days" }).click();
    await expect(page.getByRole("heading", { name: "Nothing recorded yet" })).toBeVisible();

    await page.getByRole("link", { name: "Last 30 days" }).click();
    await expect(page.getByRole("heading", { name: "We couldn't load the numbers just now." })).toBeVisible();

    await page.getByRole("button", { name: "Lock this page" }).click();
    await expect(page.getByLabel("Stats token")).toBeVisible();
  });
});

test("the questionnaire reports its steps under one visit id", async ({ page }) => {
  const events: { type: string; visitId: string; part?: string }[] = [];
  await page.route("**/api/events", (route) => {
    events.push(route.request().postDataJSON());
    return route.fulfill({ status: 204 });
  });
  const visitHeaders: (string | null)[] = [];
  await mockApi(page);
  page.on("request", (r) => {
    if (r.url().endsWith("/api/assessments")) visitHeaders.push(r.headers()["x-visit-id"] ?? null);
  });

  await page.goto("/questionnaire");
  const visitId = "6f1c2a0e-3b7d-4c4e-9a52-0d6b1f0f7e11";
  await seedDraft(page, { ...DRAFT, visitId }); // a draft restored mid-visit
  await page.getByRole("button", { name: /Review answers/ }).click();
  await page.waitForTimeout(600);
  await page.getByRole("button", { name: "Submit answers" }).click();
  await expect(page).toHaveURL(/\/assessments\//);

  const ours = events.filter((e) => e.visitId === visitId);
  // A restored draft is the same visit, so it isn't counted as started again.
  expect(ours).toEqual([
    { type: "step_completed", visitId, part: "C" },
    { type: "review_opened", visitId },
  ]);
  expect(visitHeaders).toEqual([visitId]);
});
