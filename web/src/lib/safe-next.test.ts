import { describe, expect, it } from "vitest";
import { safeNext, signInHref } from "./safe-next";

describe("safeNext", () => {
  it.each([
    ["/questionnaire", "/questionnaire"],
    ["/assessments/abc?x=1", "/assessments/abc?x=1"],
  ])("keeps a path on this site: %s", (input, out) => expect(safeNext(input)).toBe(out));

  it.each([undefined, null, 3, "", "questionnaire", "//evil.example", "/\\evil.example",
    "https://evil.example/", "javascript:alert(1)", ["/a"],
    // Become "//evil.example" only once dot segments are collapsed.
    "/.//evil.example", "/..//evil.example", "/a/..//evil.example", "/%2e//evil.example",
    "/./\\evil.example"])(
    "falls back to / for %s",
    (input) => expect(safeNext(input)).toBe("/"),
  );

  it("builds the sign-in link", () => {
    expect(signInHref("/assessments/1")).toBe("/sign-in?next=%2Fassessments%2F1");
  });
});
