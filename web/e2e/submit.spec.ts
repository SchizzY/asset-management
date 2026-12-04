import { expect, test, type Page } from "@playwright/test";
import { CREATED, DRAFT, STORAGE_KEY, mockApi, seedDraft } from "./fixtures";

const RESULT_URL = /\/assessments\/00000000-0000-4000-8000-000000000000$/;

// The app ignores clicks on the step buttons just after a step changes (it stops a
// double-click from skipping a step), so wait like a person would before moving on.
const settle = (page: Page) => page.waitForTimeout(600);

const pick = (page: Page, group: string, option: string | RegExp) =>
  page.getByRole("group", { name: group }).getByRole("radio", { name: option, exact: true }).check();

/** Answer every question by hand, the way a customer would. */
async function fillQuestionnaire(page: Page) {
  await page.getByLabel(/Year of birth/).fill("1985");
  await pick(page, "Investment horizon", "5–10 years");
  await page.getByLabel(/Initial investment amount/).fill("40,000");
  await page.getByLabel(/Planned monthly contribution/).fill("0");
  await pick(page, "Emergency fund", "3–6 months");
  await pick(page, "Income stability", "Self-employed");
  await pick(page, "Share of liquid net worth", "25–50%");
  await pick(page, "Withdrawal expectation", "No");
  await settle(page);
  await page.getByRole("button", { name: /Continue/ }).click();

  await expect(page.getByRole("heading", { name: "Risk tolerance" })).toBeVisible();
  await pick(page, "Primary goal", "Income");
  await pick(page, "Reaction to a 20% drop over three months", "Sell some");
  await pick(page, "Maximum acceptable one-year loss", "−5%");
  await page.getByRole("radio", { name: /^A — / }).check();
  await pick(page, "Investment experience", "Funds only");
  await settle(page);
  await page.getByRole("button", { name: /Continue/ }).click();

  await expect(page.getByRole("heading", { name: "Constraints" })).toBeVisible();
  await pick(page, "Base currency", "GBP");
  await page.getByRole("group", { name: "Exclusions" }).getByRole("checkbox", { name: "ESG preference" }).check();
  await page.getByLabel(/Anything else/).fill("  Saving for a deposit.  ");
  await settle(page);
  await page.getByRole("button", { name: /Review answers/ }).click();
  await expect(page.getByRole("heading", { name: "Check your answers" })).toBeVisible();
  await settle(page);
}

/** Responds to POST /api/assessments with each status in turn (the last one repeats). */
async function respondWith(page: Page, ...statuses: (number | "offline")[]) {
  const posts: unknown[] = [];
  await page.route("**/api/assessments", (route) => {
    posts.push(route.request().postDataJSON());
    const status = statuses[Math.min(posts.length, statuses.length) - 1];
    if (status === "offline") return route.abort("internetdisconnected");
    return route.fulfill({
      status,
      contentType: "application/json",
      body: JSON.stringify(status === 201 ? CREATED : { detail: "nope" }),
    });
  });
  return posts;
}

test("a customer answers every question by hand and lands on their result", async ({ page }) => {
  const posts = await mockApi(page);
  await page.goto("/questionnaire");
  await fillQuestionnaire(page);
  await page.getByRole("button", { name: "Submit answers" }).click();

  await expect(page).toHaveURL(RESULT_URL);
  expect(posts).toEqual([
    {
      yearOfBirth: 1985,
      horizon: "5_10y",
      initialAmount: 40000,
      monthlyContribution: 0,
      emergencyFund: "3_6m",
      incomeStability: "self_employed",
      liquidNetWorthShare: "25_50",
      withdrawalExpected: "no",
      primaryGoal: "income",
      drawdownReaction: "sell_some",
      maxLoss: "-5",
      portfolioPreference: "A",
      experience: "funds_only",
      baseCurrency: "GBP",
      exclusions: ["esg_preference"],
      notes: "Saving for a deposit.",
    },
  ]);
});

for (const [what, statuses, message] of [
  ["the server fails", [502, 201], /Something went wrong on our side/],
  ["the connection drops", ["offline", 201], /couldn't reach the server/],
  ["there were too many tries", [429, 201], "Too many tries. Please wait a minute and try again."],
] as const) {
  test(`when ${what}, the answers are kept and trying again works`, async ({ page }) => {
    const posts = await respondWith(page, ...statuses);
    await page.goto("/questionnaire");
    await seedDraft(page, DRAFT);
    await page.getByRole("button", { name: /Review answers/ }).click();
    await page.waitForTimeout(600);
    await page.getByRole("button", { name: "Submit answers" }).click();

    await expect(page.getByText(message)).toBeVisible();
    await expect(page).toHaveURL(/\/questionnaire$/);
    await expect(page.getByRole("heading", { name: "Check your answers" })).toBeVisible();
    const saved = await page.evaluate((k) => localStorage.getItem(k), STORAGE_KEY);
    expect(JSON.parse(saved ?? "{}").state.values.initialAmount).toBe("250000");

    await page.getByRole("button", { name: "Submit answers" }).click();
    await expect(page).toHaveURL(RESULT_URL);
    expect(posts).toHaveLength(2);
  });
}

test("answers the API rejects are flagged without losing them", async ({ page }) => {
  await respondWith(page, 422);
  await page.goto("/questionnaire");
  await seedDraft(page, DRAFT);
  await page.getByRole("button", { name: /Review answers/ }).click();
  await page.waitForTimeout(600);
  await page.getByRole("button", { name: "Submit answers" }).click();

  await expect(page.getByText(/Some answers weren't accepted/)).toBeVisible();
  await expect(page).toHaveURL(/\/questionnaire$/);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Check your answers" })).toBeVisible();
  await expect(page.getByText("250,000").or(page.getByText("250000")).first()).toBeVisible();
});

// Against the real API and database: no mocks. Run with E2E_FULL_STACK=1 when the
// API (with DATABASE_URL set) is up behind the Next server.
test.describe("full stack", () => {
  test.skip(!process.env.E2E_FULL_STACK, "set E2E_FULL_STACK=1 with the API and database running");

  test("a real submission is scored, stored and shown, and survives a refresh", async ({ page }) => {
    test.setTimeout(90_000);
    await page.goto("/questionnaire");
    await fillQuestionnaire(page);
    await page.getByRole("button", { name: "Submit answers" }).click();

    await expect(page).toHaveURL(/\/assessments\/[0-9a-f-]{36}$/, { timeout: 30_000 });
    const profile = page.locator("h1#profile");
    await expect(profile).toBeVisible({ timeout: 45_000 });
    // Sells some after a fall, -5% max loss, portfolio A: capped at Moderately conservative.
    await expect(profile).toHaveText("Moderately conservative");
    await expect(page.getByRole("heading", { name: "The funds" })).toBeVisible();
    await expect(page.getByText(/One answer set the limit/i)).toBeVisible();
    await expect(page.getByText(/priced in US dollars, not GBP/)).toBeVisible();

    await page.reload();
    await expect(profile).toHaveText("Moderately conservative", { timeout: 45_000 });
  });
});
