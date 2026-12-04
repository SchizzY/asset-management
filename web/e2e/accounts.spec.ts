import { expect, test } from "./test";
import { PASSWORD, SIGNED_OUT, expectSignedIn, fillAndSubmit, newEmail, signIn, signUp } from "./accounts";
import { DRAFT, fillQuestionnaire, mockApi, seedDraft, settle } from "./fixtures";

// Accounts (docs/accounts-design.md). Sign-up and sign-in always run for real against
// the auth database. The assessment API is mocked in the browser unless E2E_FULL_STACK=1.
const FULL_STACK = !!process.env.E2E_FULL_STACK;
const RESULT = /\/assessments\/[0-9a-f-]{36}$/;

test.describe("signed out", () => {
  test.use({ storageState: SIGNED_OUT });

  test("the header offers sign-in, and the sign-in page has no password reset", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("link", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/sign-in\?next=%2F$/);
    await expect(page.getByText(/no password reset/)).toBeVisible();
  });

  test("a wrong password is refused with a plain message", async ({ page }) => {
    await page.goto("/sign-in");
    await signIn(page, newEmail(), "not the password");
    await expect(page.getByRole("main").getByRole("alert")).toHaveText("That email and password don't match an account.");
    await expect(page).toHaveURL(/\/sign-in/);
  });

  test("a draft filled in while signed out survives signing up and can be submitted", async ({ page }) => {
    const posts = FULL_STACK ? null : await mockApi(page);
    await page.goto("/questionnaire");
    await seedDraft(page, DRAFT);
    await page.getByRole("button", { name: /Review answers/ }).click();
    await settle(page);
    await expect(page.getByText(/You'll need an account to see your result/)).toBeVisible();
    await page.getByRole("button", { name: "Sign in to see your result" }).click();

    await expect(page).toHaveURL(/\/sign-in\?next=%2Fquestionnaire$/);
    await page.getByRole("link", { name: "Create an account" }).click();
    await expect(page).toHaveURL(/\/sign-up\?next=%2Fquestionnaire$/);
    await fillAndSubmit(page, newEmail(), "Create account");

    await expect(page).toHaveURL(/\/questionnaire$/);
    await expect(page.getByRole("heading", { name: "Check your answers" })).toBeVisible();
    await expect(page.getByText("250,000").first()).toBeVisible(); // the draft is intact
    await settle(page);
    await page.getByRole("button", { name: "Submit answers" }).click();
    await expect(page).toHaveURL(FULL_STACK ? RESULT : /\/assessments\/00000000-0000-4000-8000-000000000000$/,
      { timeout: 30_000 });
    if (posts) expect(posts).toHaveLength(1);
  });

  test("the submit route refuses a signed-out caller", async ({ request, baseURL }) => {
    const res = await request.post("/api/assessments", {
      headers: { Origin: baseURL!, "Content-Type": "application/json" },
      data: {},
    });
    expect(res.status()).toBe(401);
    expect(await res.json()).toEqual({ detail: "Sign in to submit your answers." });
  });

  test("opening a result link goes to sign-in, then back to the link", async ({ page }) => {
    const id = "00000000-0000-4000-8000-000000000000";
    await page.goto(`/assessments/${id}`);
    await expect(page).toHaveURL(new RegExp(`/sign-in\\?next=%2Fassessments%2F${id}$`));
    await page.getByRole("link", { name: "Create an account" }).click();
    await expect(page).toHaveURL(/\/sign-up\?next=/);
    await fillAndSubmit(page, newEmail(), "Create account");
    await expect(page).toHaveURL(new RegExp(`/assessments/${id}$`));
    // Nobody's result has this id, so even signed in it's not found.
    await expect(page.getByRole("heading", { name: /couldn't find that result/ })).toBeVisible();
  });
});

test("signed in, the sign-in page goes straight on", async ({ page }) => {
  await page.goto("/sign-in?next=/questionnaire");
  await expect(page).toHaveURL(/\/questionnaire$/);
  await expectSignedIn(page);
});

test("signing out ends the session", async ({ browser }) => {
  // Its own account: signing out revokes the session, and the others share one.
  const context = await browser.newContext({ storageState: SIGNED_OUT });
  const page = await context.newPage();
  await signUp(page);
  await page.goto("/sign-in?next=/questionnaire");
  await expect(page).toHaveURL(/\/questionnaire$/);
  await expectSignedIn(page);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();
  await page.goto("/assessments/00000000-0000-4000-8000-000000000000");
  await expect(page).toHaveURL(/\/sign-in\?next=/);
  await context.close();
});

test("an open redirect through next= is refused", async ({ browser }) => {
  const context = await browser.newContext({ storageState: SIGNED_OUT });
  const visitor = await context.newPage();
  await visitor.goto("/sign-up?next=//evil.example/");
  await fillAndSubmit(visitor, newEmail(), "Create account");
  await expect(visitor).toHaveURL(/^http:\/\/localhost:\d+\/$/);
  await context.close();
});

test("deleting the account needs the password, then signs out for good", async ({ browser }) => {
  const context = await browser.newContext({ storageState: SIGNED_OUT });
  const page = await context.newPage();
  const email = await signUp(page);
  await page.getByRole("link", { name: email }).click();
  await expect(page).toHaveURL(/\/account$/);
  await expect(page.getByText(/within 30 days/)).toBeVisible();

  await page.getByLabel("Your password, to confirm").fill("not the password");
  await page.getByRole("button", { name: "Delete my account" }).click();
  await expect(page.getByRole("main").getByRole("alert")).toHaveText("That password isn't right.");

  await page.getByLabel("Your password, to confirm").fill(PASSWORD);
  await page.getByRole("button", { name: "Delete my account" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();

  await page.goto("/sign-in");
  await signIn(page, email);
  await expect(page.getByRole("main").getByRole("alert")).toHaveText(
    "That email and password don't match an account.",
  );
  await context.close();
});

test("with no results yet, the account page offers the questionnaire", async ({ browser }) => {
  test.skip(FULL_STACK, "the mock API's empty list; the full-stack run lists a real one");
  const context = await browser.newContext({ storageState: SIGNED_OUT });
  const page = await context.newPage();
  await signUp(page);
  await page.goto("/account");
  const mine = page.getByRole("region", { name: "My assessments" });
  await expect(mine.getByText("You haven't completed a questionnaire yet.")).toBeVisible();
  await mine.getByRole("link", { name: "Start the questionnaire" }).click();
  await expect(page).toHaveURL(/\/questionnaire$/);
  await context.close();
});

test("the account page needs sign-in", async ({ browser }) => {
  const context = await browser.newContext({ storageState: SIGNED_OUT });
  const page = await context.newPage();
  await page.goto("/account");
  await expect(page).toHaveURL(/\/sign-in\?next=%2Faccount$/);
  await context.close();
});

// Against the real API and database: no mocks.
test.describe("full stack", () => {
  test.skip(!FULL_STACK, "set E2E_FULL_STACK=1 with the API and database running");
  test.use({ storageState: SIGNED_OUT });

  test("each customer sees only their own result", async ({ page, browser }) => {
    test.setTimeout(120_000);
    const email = await signUp(page, "/questionnaire");
    await fillQuestionnaire(page);
    await page.getByRole("button", { name: "Submit answers" }).click();
    await expect(page).toHaveURL(RESULT, { timeout: 30_000 });
    await expect(page.locator("h1#profile")).toHaveText("Moderately conservative", { timeout: 45_000 });
    const url = page.url();

    // A second customer, in a fresh browser, opens the first one's link.
    const other = await browser.newContext({ storageState: SIGNED_OUT });
    const otherPage = await other.newPage();
    await signUp(otherPage);
    await otherPage.goto(url);
    await expect(otherPage.getByRole("heading", { name: /couldn't find that result/ })).toBeVisible();
    await expect(otherPage.locator("h1#profile")).toHaveCount(0);
    await other.close();

    // The first customer, signed out and back in, still sees it.
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();
    await page.goto(url);
    await expect(page).toHaveURL(/\/sign-in\?next=/);
    await signIn(page, email, PASSWORD);
    await expect(page).toHaveURL(url);
    await expect(page.locator("h1#profile")).toHaveText("Moderately conservative", { timeout: 45_000 });
  });

  test("My assessments lists the customer's result and opens it; nobody else sees it", async ({ page, browser }) => {
    test.setTimeout(120_000);
    await signUp(page, "/questionnaire");
    await fillQuestionnaire(page);
    await page.getByRole("button", { name: "Submit answers" }).click();
    await expect(page).toHaveURL(RESULT, { timeout: 30_000 });
    await expect(page.locator("h1#profile")).toBeVisible({ timeout: 45_000 });
    const url = page.url();
    const id = url.split("/").at(-1)!;

    await page.goto("/account");
    const mine = page.getByRole("region", { name: "My assessments" });
    const links = mine.getByRole("link");
    await expect(links).toHaveCount(1);
    await expect(links).toHaveAttribute("href", `/assessments/${id}`);
    const today = new Date().toLocaleDateString("en-GB", {
      day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
    });
    await expect(links).toHaveText(`${today} Moderately conservative`);
    await links.click();
    await expect(page).toHaveURL(url);
    await expect(page.locator("h1#profile")).toHaveText("Moderately conservative", { timeout: 45_000 });

    // A second customer's account page lists nothing of the first one's.
    const other = await browser.newContext({ storageState: SIGNED_OUT });
    const otherPage = await other.newPage();
    await signUp(otherPage);
    await otherPage.goto("/account");
    const theirs = otherPage.getByRole("region", { name: "My assessments" });
    await expect(theirs.getByText("You haven't completed a questionnaire yet.")).toBeVisible();
    await expect(otherPage.locator(`a[href="/assessments/${id}"]`)).toHaveCount(0);
    await other.close();
  });

  test("after deleting the account its result can't be opened by anyone", async ({ page }) => {
    test.setTimeout(120_000);
    const email = await signUp(page, "/questionnaire");
    await fillQuestionnaire(page);
    await page.getByRole("button", { name: "Submit answers" }).click();
    await expect(page).toHaveURL(RESULT, { timeout: 30_000 });
    await expect(page.locator("h1#profile")).toBeVisible({ timeout: 45_000 });
    const url = page.url();

    await page.goto("/account");
    await page.getByLabel("Your password, to confirm").fill(PASSWORD);
    await page.getByRole("button", { name: "Delete my account" }).click();
    await expect(page).toHaveURL(/\/$/);

    // The old password no longer works.
    await page.goto(url);
    await expect(page).toHaveURL(/\/sign-in\?next=/);
    await signIn(page, email);
    await expect(page.getByRole("main").getByRole("alert")).toHaveText(
      "That email and password don't match an account.",
    );
    // A new account under the same email is a different person to us: not found.
    await page.getByRole("link", { name: "Create an account" }).click();
    await expect(page).toHaveURL(/\/sign-up\?next=/);
    await fillAndSubmit(page, email, "Create account");
    await expect(page).toHaveURL(url);
    await expect(page.getByRole("heading", { name: /couldn't find that result/ })).toBeVisible();
  });
});
