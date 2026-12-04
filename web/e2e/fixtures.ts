import type { Page } from "@playwright/test";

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

/** What POST /assessments returns (see AssessmentCreated in api/schemas.py). */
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
