import { expect, test, type Page } from "@playwright/test";

// A complete draft, saved on Part C (step 2), so the next button is "Review answers".
const DRAFT = {
  step: 2,
  values: {
    yearOfBirth: "1990",
    horizon: "10y_plus",
    initialAmount: "250000",
    monthlyContribution: "5000",
    emergencyFund: "6m_plus",
    incomeStability: "salaried",
    liquidNetWorthShare: "10_25",
    withdrawalExpected: "no",
    primaryGoal: "balanced_growth",
    drawdownReaction: "hold",
    maxLoss: "-15",
    portfolioPreference: "B",
    experience: "stocks_etfs",
    baseCurrency: "AED",
    exclusions: ["no_crypto"],
    notes: "",
  },
};

/** Opens the questionnaire on Part C with the draft restored; counts submissions. */
async function openPartC(page: Page, { delayMs = 0 } = {}) {
  const posts: unknown[] = [];
  await page.route("**/api/assessments", async (route) => {
    posts.push(route.request().postDataJSON());
    if (delayMs) await new Promise((r) => setTimeout(r, delayMs));
    await route.fulfill({
      status: 201,
      contentType: "application/json",
      body: JSON.stringify({ id: "00000000-0000-4000-8000-000000000000", message: "assessments" }),
    });
  });
  await page.goto("/questionnaire");
  await page.evaluate((d) => localStorage.setItem("asset-management.questionnaire", JSON.stringify({ state: d, version: 1 })), DRAFT);
  await page.reload();
  await expect(page.getByRole("button", { name: /Review answers/ })).toBeVisible();
  return posts;
}

test("double-clicking Review answers shows the review and submits nothing", async ({ page }) => {
  const posts = await openPartC(page);

  await page.getByRole("button", { name: /Review answers/ }).dblclick();

  await expect(page.getByRole("heading", { name: "Check your answers" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Submit answers" })).toBeVisible();
  await page.waitForTimeout(1000); // give a stray submit time to fire
  expect(posts).toHaveLength(0);
});

test("a deliberate click on Submit answers sends exactly one submission", async ({ page }) => {
  const posts = await openPartC(page);
  await page.getByRole("button", { name: /Review answers/ }).click();
  await expect(page.getByRole("heading", { name: "Check your answers" })).toBeVisible();
  await page.waitForTimeout(600); // past the step-change guard, like a person reading

  await page.getByRole("button", { name: "Submit answers" }).click();

  await expect(page.getByRole("heading", { name: /your answers are in/ })).toBeVisible();
  expect(posts).toHaveLength(1);

  await page.reload();
  await expect(page.getByLabel(/Year of birth/)).toHaveValue("");
  await expect(page.getByText(/restored the answers/)).toHaveCount(0);
});

test("double-clicking Submit answers sends exactly one submission", async ({ page }) => {
  const posts = await openPartC(page, { delayMs: 800 });
  await page.getByRole("button", { name: /Review answers/ }).click();
  await expect(page.getByRole("heading", { name: "Check your answers" })).toBeVisible();
  await page.waitForTimeout(600);

  await page.getByRole("button", { name: "Submit answers" }).dblclick();

  await expect(page.getByRole("heading", { name: /your answers are in/ })).toBeVisible();
  expect(posts).toHaveLength(1);
});
