import { expect, type Page } from "@playwright/test";

export const STORAGE_KEY = "asset-management.questionnaire";

// A complete draft, saved on Part C (step 2), so the next button is "Review answers".
export const DRAFT = {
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

/** Stores a draft the way the app does, then reloads so it is restored. */
export async function seedDraft(page: Page, state: unknown) {
  await page.evaluate(
    ([key, s]) => localStorage.setItem(key as string, JSON.stringify({ state: s, version: 1 })),
    [STORAGE_KEY, state],
  );
  await page.reload();
}

/** What POST /assessments returns (see AssessmentCreated in api/app/schemas). */
export const CREATED = {
  id: "00000000-0000-4000-8000-000000000000",
  message: "assessments",
  profile: "balanced",
  scoringVersion: "scoring_v2",
  bindingLimit: {
    code: "loss_up_to_15",
    maxProfile: "balanced",
    reason: "Accepts at most a 15% loss in a year.",
  },
  reasons: [
    "Capacity 95.93 and tolerance 69.50 combine to 76.11, in the aggressive band (74.38 or above).",
    "Capped at balanced: Accepts at most a 15% loss in a year.",
  ],
};

export async function mockApi(page: Page) {
  const posts: unknown[] = [];
  await page.route("**/api/assessments", (route) => {
    posts.push(route.request().postDataJSON());
    return route.fulfill({
      status: 201,
      contentType: "application/json",
      body: JSON.stringify(CREATED),
    });
  });
  return posts;
}

// The app ignores clicks on the step buttons just after a step changes (it stops a
// double-click from skipping a step), so wait like a person would before moving on.
export const settle = (page: Page) => page.waitForTimeout(600);

const pick = (page: Page, group: string, option: string | RegExp) =>
  page.getByRole("group", { name: group }).getByRole("radio", { name: option, exact: true }).check();

/** Answer every question by hand, the way a customer would. */
export async function fillQuestionnaire(page: Page) {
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
