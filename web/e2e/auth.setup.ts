import { test as setup } from "@playwright/test";
import { AUTH_FILE } from "../playwright.config";
import { signUp } from "./accounts";

// One fresh account per run, shared by the tests through its cookies.
setup("sign up a test user", async ({ page }) => {
  await signUp(page);
  await page.context().storageState({ path: AUTH_FILE });
});
