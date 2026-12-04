import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { DRAFT, seedDraft } from "./fixtures";

/** Every WCAG 2.1 A/AA rule axe can check automatically. */
async function violations(page: Page) {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  return violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(", ")})`);
}

test("home page", async ({ page }) => {
  await page.goto("/");
  expect(await violations(page)).toEqual([]);
});

for (const step of [0, 1, 2]) {
  test(`questionnaire part ${"ABC"[step]}`, async ({ page }) => {
    await page.goto("/questionnaire");
    await seedDraft(page, { ...DRAFT, step });
    expect(await violations(page)).toEqual([]);
  });
}

test("questionnaire with errors showing", async ({ page }) => {
  await page.goto("/questionnaire");
  await page.waitForTimeout(600);
  await page.getByRole("button", { name: /Continue/ }).click();
  await expect(page.getByRole("alert").first()).toBeVisible();
  expect(await violations(page)).toEqual([]);
});

test("review page", async ({ page }) => {
  await page.goto("/questionnaire");
  await seedDraft(page, { ...DRAFT, step: 3 });
  await expect(page.getByRole("heading", { name: "Check your answers" })).toBeVisible();
  expect(await violations(page)).toEqual([]);
});

test("result not found", async ({ page }) => {
  await page.goto("/assessments/not-a-real-id");
  expect(await violations(page)).toEqual([]);
});

test.describe("full stack", () => {
  test.skip(!process.env.E2E_A11Y_RESULT_ID, "set E2E_A11Y_RESULT_ID to a stored assessment id");

  test("result page", async ({ page }) => {
    await page.goto(`/assessments/${process.env.E2E_A11Y_RESULT_ID}`);
    await expect(page.locator("h1#profile")).toBeVisible({ timeout: 45_000 });
    await page.locator("details summary").click(); // the numbers behind it, open too
    expect(await violations(page)).toEqual([]);
  });
});
