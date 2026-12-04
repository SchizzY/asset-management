// The form half of the shared validation cases in contracts/assessment-validation.json.
// api/tests/test_validation_parity.py runs the same cases against the API's Pydantic
// model; both must reach the verdict each case expects, so the two can't drift apart.

import { readFileSync } from "node:fs";
import { describe, expect, test } from "vitest";
import * as OPTIONS from "./options";
import { questionnaireSchema, toSubmission, type QuestionnaireValues } from "./schema";

type Payload = Record<string, unknown>;
type Case = { name: string; set?: Payload; drop?: string[]; expect: "accept" | "reject"; form?: boolean };
const CONTRACT: { base: Payload; options: Record<string, string[]>; cases: Case[] } = JSON.parse(
  readFileSync(new URL("../../../../contracts/assessment-validation.json", import.meta.url), "utf8"),
);

const resolve = (v: unknown): unknown => {
  if (typeof v !== "string") return v;
  if (v.startsWith("$AGE:")) return new Date().getFullYear() - Number(v.slice(5));
  if (v.startsWith("$REPEAT:")) {
    const rest = v.slice(8);
    const i = rest.lastIndexOf(":");
    return rest.slice(0, i).repeat(Number(rest.slice(i + 1)));
  }
  return v;
};

function payload(c: Partial<Case>): Payload {
  const p: Payload = {};
  for (const [k, v] of Object.entries({ ...CONTRACT.base, ...c.set })) p[k] = resolve(v);
  for (const k of c.drop ?? []) delete p[k];
  return p;
}

/** What a customer would have typed into the form to send this payload. */
const asForm = (p: Payload) =>
  ({
    ...p,
    yearOfBirth: String(p.yearOfBirth),
    initialAmount: String(p.initialAmount),
    monthlyContribution: String(p.monthlyContribution),
    notes: p.notes ?? "",
  }) as QuestionnaireValues;

describe("form validation matches the API", () => {
  for (const c of CONTRACT.cases.filter((c) => c.form !== false)) {
    test(c.name, () => {
      const p = payload(c);
      const parsed = questionnaireSchema.safeParse(asForm(p));
      expect(parsed.success ? "accept" : "reject").toBe(c.expect);
      // What the form sends must be exactly the payload the API was checked with.
      if (parsed.success && typeof p.notes !== "string") expect(toSubmission(parsed.data)).toEqual(p);
    });
  }
});

const FORM_OPTIONS: Record<string, readonly { value: string }[]> = {
  horizon: OPTIONS.HORIZON,
  emergencyFund: OPTIONS.EMERGENCY_FUND,
  incomeStability: OPTIONS.INCOME_STABILITY,
  liquidNetWorthShare: OPTIONS.LIQUID_NET_WORTH_SHARE,
  withdrawalExpected: OPTIONS.YES_NO,
  primaryGoal: OPTIONS.PRIMARY_GOAL,
  drawdownReaction: OPTIONS.DRAWDOWN_REACTION,
  maxLoss: OPTIONS.MAX_LOSS,
  portfolioPreference: OPTIONS.PORTFOLIO_PREFERENCE,
  experience: OPTIONS.EXPERIENCE,
  baseCurrency: OPTIONS.BASE_CURRENCY,
  exclusions: OPTIONS.EXCLUSIONS,
};

test("the form offers exactly the option values the API accepts", () => {
  expect(Object.keys(FORM_OPTIONS).sort()).toEqual(Object.keys(CONTRACT.options).sort());
  for (const [field, opts] of Object.entries(FORM_OPTIONS)) {
    expect(opts.map((o) => o.value).sort(), field).toEqual([...CONTRACT.options[field]].sort());
  }
});
