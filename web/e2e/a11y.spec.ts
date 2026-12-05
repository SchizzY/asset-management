import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "./test";
import { DRAFT, fillQuestionnaire, seedDraft } from "./fixtures";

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

// Against the real API and database (CI's e2e job): makes its own assessment, since
// that database starts empty, then checks the result at phone and desktop widths
// (the funds are cards on a phone and a table on a desktop).
test.describe("full stack", () => {
  test.skip(!process.env.E2E_FULL_STACK, "set E2E_FULL_STACK=1 with the API and database running");

  test("result page", async ({ page }) => {
    test.setTimeout(120_000);
    await page.goto("/questionnaire");
    await fillQuestionnaire(page);
    await page.getByRole("button", { name: "Submit answers" }).click();
    await expect(page).toHaveURL(/\/assessments\/[0-9a-f-]{36}$/, { timeout: 30_000 });
    await expect(page.locator("h1#profile")).toBeVisible({ timeout: 45_000 });
    await page.locator("details summary").click(); // the numbers behind it, open too

    for (const width of [390, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await violations(page), `at ${width}px`).toEqual([]);
    }
  });
});
