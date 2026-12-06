import { z } from "zod";
import {
  BASE_CURRENCY,
  DRAWDOWN_REACTION,
  EMERGENCY_FUND,
  EXCLUSIONS,
  EXPERIENCE,
  HORIZON,
  INCOME_STABILITY,
  LIQUID_NET_WORTH_SHARE,
  MAX_LOSS,
  PORTFOLIO_PREFERENCE,
  PRIMARY_GOAL,
  YES_NO,
  values,
} from "./options";

const choose = "Please choose an option.";
const choice = <V extends string>(o: readonly { value: V }[]) =>
  z.enum(values(o), { error: choose });

// Free-entry amounts are kept as strings in the form (so "10,000" can be typed)
// and parsed to numbers on submit. Commas and spaces are ignored.
export const parseAmount = (s: string) => Number(s.replace(/[,\s]/g, ""));
const amountPattern = /^\d[\d,\s]*(\.\d{1,2})?$/;
// Same sanity ceiling as the API (api/app/schemas MAX_AMOUNT); not a product limit.
const MAX_AMOUNT = 1_000_000_000_000;
const tooLarge = "That amount is too large. Please check it.";
// Control characters other than tab / newline / carriage return, as the API rejects.
const CONTROL = /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/;

const MIN_AGE = 18;
const MAX_AGE = 110;

export const questionnaireSchema = z
  .object({
    // Section A — Risk capacity
    yearOfBirth: z
      .string()
      .trim()
      .min(1, "Please enter your year of birth.")
      .regex(/^\d{4}$/, "Enter a four-digit year, e.g. 1985.")
      .refine((s) => {
        const age = new Date().getFullYear() - Number(s);
        return age >= MIN_AGE && age <= MAX_AGE;
      }, `You need to be at least ${MIN_AGE} to use this service.`),
    horizon: choice(HORIZON),
    initialAmount: z
      .string()
      .trim()
      .min(1, "Please enter an amount.")
      .regex(amountPattern, "Enter a number, e.g. 25,000.")
      .refine((s) => parseAmount(s) > 0, "The initial amount must be more than zero.")
      .refine((s) => parseAmount(s) <= MAX_AMOUNT, tooLarge),
    monthlyContribution: z
      .string()
      .trim()
      .min(1, "Enter an amount, or 0 if you don't plan to add money.")
      .regex(amountPattern, "Enter a number, e.g. 500 — or 0.")
      .refine((s) => parseAmount(s) <= MAX_AMOUNT, tooLarge),
    emergencyFund: choice(EMERGENCY_FUND),
    incomeStability: choice(INCOME_STABILITY),
    liquidNetWorthShare: choice(LIQUID_NET_WORTH_SHARE),
    withdrawalExpected: choice(YES_NO),

    // Section B — Risk tolerance
    primaryGoal: choice(PRIMARY_GOAL),
    drawdownReaction: choice(DRAWDOWN_REACTION),
    maxLoss: choice(MAX_LOSS),
    portfolioPreference: choice(PORTFOLIO_PREFERENCE),
    experience: choice(EXPERIENCE),

    // Section C — Constraints
    baseCurrency: choice(BASE_CURRENCY),
    exclusions: z
      .array(z.enum(values(EXCLUSIONS)))
      .min(1, "Choose at least one — pick “None” if nothing applies.")
      .refine(
        (a) => !(a.includes("none") && a.length > 1),
        "“None” can't be combined with other exclusions.",
      )
      .refine((a) => new Set(a).size === a.length, "Each exclusion can only be chosen once."),

    // Optional
    notes: z
      .string()
      .max(1000, "Please keep this under 1,000 characters.")
      .refine((s) => !CONTROL.test(s), "Please remove any unusual hidden characters."),
  });

export type QuestionnaireValues = z.infer<typeof questionnaireSchema>;
export type FieldName = keyof QuestionnaireValues;

export const emptyValues: QuestionnaireValues = {
  yearOfBirth: "",
  horizon: undefined as never,
  initialAmount: "",
  monthlyContribution: "",
  emergencyFund: undefined as never,
  incomeStability: undefined as never,
  liquidNetWorthShare: undefined as never,
  withdrawalExpected: undefined as never,
  primaryGoal: undefined as never,
  drawdownReaction: undefined as never,
  maxLoss: undefined as never,
  portfolioPreference: undefined as never,
  experience: undefined as never,
  baseCurrency: undefined as never,
  exclusions: [],
  notes: "",
};

export const STEPS = [
  {
    id: "A",
    title: "Risk capacity",
    blurb: "Your circumstances — how much risk you can afford to take.",
    fields: [
      "yearOfBirth",
      "horizon",
      "initialAmount",
      "monthlyContribution",
      "emergencyFund",
      "incomeStability",
      "liquidNetWorthShare",
      "withdrawalExpected",
    ],
  },
  {
    id: "B",
    title: "Risk tolerance",
    blurb: "How you feel about risk — how much you're comfortable living with.",
    fields: [
      "primaryGoal",
      "drawdownReaction",
      "maxLoss",
      "portfolioPreference",
      "experience",
    ],
  },
  {
    id: "C",
    title: "Constraints",
    blurb: "Your currency, anything you'd rather not invest in, and anything else we should know.",
    fields: ["baseCurrency", "exclusions", "notes"],
  },
] as const satisfies readonly { id: string; title: string; blurb: string; fields: readonly FieldName[] }[];

/** Shape sent to the backend: amounts as numbers, optional note as null when blank. */
export function toSubmission(v: QuestionnaireValues) {
  return {
    ...v,
    yearOfBirth: Number(v.yearOfBirth),
    initialAmount: parseAmount(v.initialAmount),
    monthlyContribution: parseAmount(v.monthlyContribution),
    notes: v.notes.trim() || null,
  };
}
