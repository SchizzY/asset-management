import { expect, type Page } from "@playwright/test";

export const PASSWORD = "correct horse battery";

/** A unique address per call, so runs never collide with an existing account. */
export const newEmail = () =>
  `e2e-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}@example.com`;

/** Signs up through the page, the way a customer would; returns the email. */
export async function signUp(page: Page, next?: string, email = newEmail()): Promise<string> {
  await page.goto(next ? `/sign-up?next=${encodeURIComponent(next)}` : "/sign-up");
  await fillAndSubmit(page, email, "Create account");
  await expect(page).not.toHaveURL(/\/sign-up/);
  await expectSignedIn(page);
  return email;
}

/** On a sign-in or sign-up page: enter the details and press `button`. */
export async function fillAndSubmit(page: Page, email: string, button: string, password = PASSWORD) {
  await expect(page.getByRole("button", { name: button })).toBeEnabled(); // hydrated
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: button }).click();
}

export async function signIn(page: Page, email: string, password = PASSWORD) {
  await fillAndSubmit(page, email, "Sign in", password);
}

export const expectSignedIn = (page: Page) =>
  expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();

/** A context with no cookies or storage: a visitor who never signed in. */
export const SIGNED_OUT = { cookies: [], origins: [] };
