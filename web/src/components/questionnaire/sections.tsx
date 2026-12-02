import { useWatch, type UseFormReturn } from "react-hook-form";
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
  PRIMARY_GOAL,
  YES_NO,
} from "@/lib/questionnaire/options";
import { STEPS, type FieldName, type QuestionnaireValues } from "@/lib/questionnaire/schema";
import { ChoiceField, MultiChoiceField, NotesField, TextField } from "./fields";
import { PortfolioPreferenceField } from "./portfolio-field";

export const NUMBER: Partial<Record<FieldName, number>> = Object.fromEntries(
  STEPS.flatMap((s) => s.fields)
    .filter((f) => f !== "notes")
    .map((f, i) => [f, i + 1]),
);

type F = { form: UseFormReturn<QuestionnaireValues> };

export function StepIntro({ step }: { step: number }) {
  const s = STEPS[step];
  return (
    <div className="pt-12 pb-4">
      <p className="mb-3 text-xs tracking-[0.2em] text-muted-foreground uppercase">
        Part {s.id} of {STEPS[STEPS.length - 1].id}
      </p>
      <h1 className="text-4xl sm:text-5xl">{s.title}</h1>
      <p className="mt-3 max-w-xl text-muted-foreground">{s.blurb}</p>
    </div>
  );
}

function SectionA({ form }: F) {
  const currency = useWatch({ control: form.control, name: "baseCurrency" });
  const amountHint = currency
    ? `In ${currency}.`
    : "In your base currency — you'll choose it in Part C.";
  return (
    <>
      <TextField
        form={form}
        n={NUMBER.yearOfBirth}
        name="yearOfBirth"
        label="Year of birth"
        placeholder="e.g. 1985"
        inputMode="numeric"
        autoComplete="bday-year"
        maxLength={4}
        widthClass="max-w-40"
      />
      <ChoiceField form={form} n={NUMBER.horizon} name="horizon" label="Investment horizon" options={HORIZON} columns={4} />
      <TextField
        form={form}
        n={NUMBER.initialAmount}
        name="initialAmount"
        label="Initial investment amount"
        description={amountHint}
        placeholder="25,000"
        inputMode="decimal"
        prefix={currency}
      />
      <TextField
        form={form}
        n={NUMBER.monthlyContribution}
        name="monthlyContribution"
        label="Planned monthly contribution"
        description={`May be zero. ${amountHint}`}
        placeholder="0"
        inputMode="decimal"
        prefix={currency}
      />
      <ChoiceField form={form} n={NUMBER.emergencyFund} name="emergencyFund" label="Emergency fund" options={EMERGENCY_FUND} columns={4} />
      <ChoiceField form={form} n={NUMBER.incomeStability} name="incomeStability" label="Income stability" options={INCOME_STABILITY} columns={2} />
      <ChoiceField form={form} n={NUMBER.liquidNetWorthShare} name="liquidNetWorthShare" label="Share of liquid net worth" options={LIQUID_NET_WORTH_SHARE} columns={4} />
      <ChoiceField
        form={form}
        n={NUMBER.withdrawalExpected}
        name="withdrawalExpected"
        label="Withdrawal expectation"
        description="Do you expect to withdraw more than 25% within 3 years?"
        options={YES_NO}
        columns={4}
      />
    </>
  );
}

function SectionB({ form }: F) {
  return (
    <>
      <ChoiceField form={form} n={NUMBER.primaryGoal} name="primaryGoal" label="Primary goal" options={PRIMARY_GOAL} columns={2} />
      <ChoiceField
        form={form}
        n={NUMBER.drawdownReaction}
        name="drawdownReaction"
        label="Reaction to a 20% drop over three months"
        options={DRAWDOWN_REACTION}
        columns={4}
      />
      <ChoiceField form={form} n={NUMBER.maxLoss} name="maxLoss" label="Maximum acceptable one-year loss" options={MAX_LOSS} columns={4} />
      <PortfolioPreferenceField form={form} n={NUMBER.portfolioPreference!} />
      <ChoiceField form={form} n={NUMBER.experience} name="experience" label="Investment experience" options={EXPERIENCE} columns={2} />
    </>
  );
}

function SectionC({ form }: F) {
  return (
    <>
      <ChoiceField form={form} n={NUMBER.baseCurrency} name="baseCurrency" label="Base currency" options={BASE_CURRENCY} columns={4} />
      <MultiChoiceField
        form={form}
        n={NUMBER.exclusions}
        name="exclusions"
        label="Exclusions"
        description="Select all that apply."
        options={EXCLUSIONS}
        exclusiveValue="none"
        columns={2}
      />
      <NotesField form={form} label="Anything else about your circumstances we should know?" />
    </>
  );
}

export const SECTIONS = [SectionA, SectionB, SectionC];
