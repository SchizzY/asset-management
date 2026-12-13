import { SIGNED_OUT } from "./accounts";
import { DRAFT, fillQuestionnaire, seedDraft } from "./fixtures";
import { expect, test } from "./test";

const RESULT = /\/assessments\/[0-9a-f-]{36}$/;

// Anything that isn't an id is "not found" without asking the API, signed in or out.
test("a result that isn't found points a signed-in customer to My assessments", async ({ page }) => {
  await page.goto("/assessments/not-a-real-id");
  await expect(page.getByRole("heading", { name: "We couldn't find that result." })).toBeVisible();
  await expect(page.getByRole("main").getByRole("link", { name: "My assessments" })).toHaveAttribute(
    "href",
    "/account",
  );
  await expect(page.getByText(/only reachable/)).toHaveCount(0);
});

test.describe("signed out", () => {
  test.use({ storageState: SIGNED_OUT });

  test("a result that isn't found asks the visitor to sign in", async ({ page }) => {
    await page.goto("/assessments/not-a-real-id");
    const signIn = page.getByRole("main").getByRole("link", { name: "Sign in" });
    await expect(signIn).toHaveAttribute("href", "/sign-in?next=%2Faccount");
    await expect(page.getByText(/only reachable/)).toHaveCount(0);
  });
});

// The results page itself needs the real API and database (CI's e2e job).
test.describe("full stack", () => {
  test.skip(!process.env.E2E_FULL_STACK, "set E2E_FULL_STACK=1 with the API and database running");

  test("on a phone, the result says it isn't advice, what the mix has lost before, and what the figures mean", async ({
    page,
  }) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/questionnaire");
    await fillQuestionnaire(page); // £40,000, capped at Moderately conservative by a 5% loss limit
    await page.getByRole("button", { name: "Submit answers" }).click();
    await expect(page).toHaveURL(RESULT, { timeout: 30_000 });
    // Landing on the result says it was submitted; no toast over the page.
    expect(await page.getByText("Answers submitted").count()).toBe(0);
    await expect(page.locator("h1#profile")).toHaveText("Moderately conservative", { timeout: 45_000 });

    const header = page.getByRole("region", { name: "Moderately conservative" });
    await expect(header.getByText(/not financial advice/)).toBeVisible();

    const mix = page.getByRole("region", { name: "The suggested mix" });
    await expect(mix.getByText(/mixes like this one fell by about 19–22% at their worst/)).toBeVisible();
    await expect(mix.getByText(/On £40,000 that is about £7,600–£8,800/)).toBeVisible();
    await expect(mix.getByText(/more than the 5% you said you'd accept/)).toBeVisible();
    await expect(mix.getByText(/not a forecast/)).toBeVisible();
    // Portfolio A (-19% drawdown floor) filters out Gold (-26.3%) and moves it safely to Cash.
    await expect(mix.getByText(/can still fall sharply/)).toHaveCount(0);

    const funds = page.getByRole("region", { name: "The funds" });
    await expect(funds.getByText(/Typical swing:/)).toBeVisible();
    await expect(funds.getByText(/Worst fall:/)).toBeVisible();
  });

  // Sharia: one global Islamic fund (UMMA) fills both the developed and emerging parts.
  test("a fund covering two parts is shown once, with amounts in whole units", async ({ page }) => {
    test.setTimeout(120_000);
    await page.goto("/questionnaire");
    await seedDraft(page, {
      ...DRAFT,
      step: 3,
      values: {
        ...DRAFT.values,
        initialAmount: "1501",
        monthlyContribution: "100",
        baseCurrency: "AED",
        exclusions: ["sharia_only"],
      },
    });
    await page.getByRole("button", { name: "Submit answers" }).click();
    await expect(page).toHaveURL(RESULT, { timeout: 30_000 });
    await expect(page.locator("h1#profile")).toBeVisible({ timeout: 45_000 });

    const funds = page.getByRole("region", { name: "The funds" });
    for (const width of [390, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(funds.getByText("UMMA", { exact: true }).locator("visible=true"), `at ${width}px`).toHaveCount(1);
      const covers = funds.getByText(
        /Covers 3 parts: other developed-market shares [\d.]+%, developed-market value shares [\d.]+% and emerging-market shares/,
      );
      await expect(covers.locator("visible=true"), `at ${width}px`).toHaveCount(1);
    }
    await expect(page.locator("article")).not.toContainText(/AED\s?[\d,]+\.\d/);
  });
});
