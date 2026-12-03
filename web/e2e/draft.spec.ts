import { expect, test } from "@playwright/test";
import { DRAFT, STORAGE_KEY, mockApi, seedDraft } from "./fixtures";

const stored = (page: import("@playwright/test").Page) =>
  page.evaluate((key) => localStorage.getItem(key), STORAGE_KEY);

test("a saved draft is restored, and Start over clears it", async ({ page }) => {
  await page.goto("/questionnaire");
  await seedDraft(page, { ...DRAFT, step: 0 });
  await expect(page.getByText(/restored the answers/)).toBeVisible();
  await expect(page.getByLabel(/Year of birth/)).toHaveValue("1990");

  await page.getByRole("button", { name: "Start over" }).click();
  await expect(page.getByText(/restored the answers/)).toHaveCount(0);
  await expect(page.getByLabel(/Year of birth/)).toHaveValue("");
  await expect.poll(() => stored(page)).toBeNull();

  await page.reload();
  await expect(page.getByRole("button", { name: /Continue/ })).toBeVisible();
  await expect(page.getByText(/restored the answers/)).toHaveCount(0);
});

test("a corrupted draft is discarded instead of crashing the page", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/questionnaire");
  await seedDraft(page, { step: 3, values: { ...DRAFT.values, exclusions: null, horizon: "forever" } });
  await expect(page.getByRole("heading", { name: "Risk capacity" })).toBeVisible();
  await expect(page.getByLabel(/Year of birth/)).toHaveValue("1990");
  expect(errors).toEqual([]);
});

test("everything still works when the browser blocks storage writes", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const posts = await mockApi(page);
  await page.goto("/questionnaire");
  await page.addInitScript(() => {
    const deny = () => {
      throw new DOMException("blocked", "SecurityError");
    };
    Storage.prototype.setItem = deny;
    Storage.prototype.removeItem = deny;
  });
  await seedDraft(page, DRAFT);
  await page.getByRole("button", { name: /Review answers/ }).click();
  await expect(page.getByRole("heading", { name: "Check your answers" })).toBeVisible();
  await page.waitForTimeout(600);
  await page.getByRole("button", { name: "Submit answers" }).click();
  await expect(page.getByText(/your answers are in/)).toBeVisible();
  await expect(page.getByText("Answers submitted")).toBeVisible();
  expect(posts).toHaveLength(1);

  await page.getByRole("button", { name: "Start a new questionnaire" }).click();
  await expect(page.getByRole("heading", { name: "Risk capacity" })).toBeVisible();
  await expect(page.getByLabel(/Year of birth/)).toHaveValue("");
  expect(errors).toEqual([]);
});

test("Continue straight after Back is not ignored", async ({ page }) => {
  await page.goto("/questionnaire");
  await seedDraft(page, { ...DRAFT, step: 1 });
  await page.getByRole("button", { name: "Back" }).click();
  await expect(page.getByRole("heading", { name: "Risk capacity" })).toBeVisible();
  await page.getByRole("button", { name: /Continue/ }).click();
  await expect(page.getByRole("heading", { name: "Risk tolerance" })).toBeVisible();
});

test("after submitting, the progress steps are not clickable", async ({ page }) => {
  await mockApi(page);
  await page.goto("/questionnaire");
  await seedDraft(page, DRAFT);
  await page.getByRole("button", { name: /Review answers/ }).click();
  await expect(page.getByRole("heading", { name: "Check your answers" })).toBeVisible();
  await page.waitForTimeout(600);
  await page.getByRole("button", { name: "Submit answers" }).click();
  await expect(page.getByText(/your answers are in/)).toBeVisible();
  const steps = page.getByRole("navigation", { name: "Progress" }).getByRole("button");
  for (const b of await steps.all()) await expect(b).toBeDisabled();
});
