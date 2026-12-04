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
  labelOf,
} from "@/lib/questionnaire/options";
import { STEPS, parseAmount, type FieldName, type QuestionnaireValues } from "@/lib/questionnaire/schema";
import { NUMBER } from "./sections";

const money = (s: string, ccy?: string) => {
  const n = parseAmount(s);
  if (!Number.isFinite(n)) return s || "—";
  return `${ccy ? ccy + " " : ""}${n.toLocaleString("en-US", { maximumFractionDigits: 2 })}`;
};

export function Review({ values: v, onEdit }: { values: QuestionnaireValues; onEdit: (s: number) => void }) {
  const ccy = v.baseCurrency;
  const sections: { step: number; rows: [FieldName, string, string][] }[] = [
    {
      step: 0,
      rows: [
        ["yearOfBirth", "Year of birth", v.yearOfBirth || "—"],
        ["horizon", "Investment horizon", labelOf(HORIZON, v.horizon)],
        ["initialAmount", "Initial investment amount", money(v.initialAmount, ccy)],
        ["monthlyContribution", "Planned monthly contribution", money(v.monthlyContribution, ccy)],
        ["emergencyFund", "Emergency fund", labelOf(EMERGENCY_FUND, v.emergencyFund)],
        ["incomeStability", "Income stability", labelOf(INCOME_STABILITY, v.incomeStability)],
        ["liquidNetWorthShare", "Share of liquid net worth", labelOf(LIQUID_NET_WORTH_SHARE, v.liquidNetWorthShare)],
        ["withdrawalExpected", "Withdraw more than 25% within 3 years", labelOf(YES_NO, v.withdrawalExpected)],
      ],
    },
    {
      step: 1,
      rows: [
        ["primaryGoal", "Primary goal", labelOf(PRIMARY_GOAL, v.primaryGoal)],
        ["drawdownReaction", "Reaction to a 20% drop over three months", labelOf(DRAWDOWN_REACTION, v.drawdownReaction)],
        ["maxLoss", "Maximum acceptable one-year loss", labelOf(MAX_LOSS, v.maxLoss)],
        [
          "portfolioPreference",
          "Portfolio preference",
          v.portfolioPreference
            ? `${v.portfolioPreference} — ${PORTFOLIO_PREFERENCE.find((p) => p.value === v.portfolioPreference)?.hint}`
            : "—",
        ],
        ["experience", "Investment experience", labelOf(EXPERIENCE, v.experience)],
      ],
    },
    {
      step: 2,
      rows: [
        ["baseCurrency", "Base currency", labelOf(BASE_CURRENCY, v.baseCurrency)],
        ["exclusions", "Exclusions", v.exclusions.map((e) => labelOf(EXCLUSIONS, e)).join(", ") || "—"],
        ["notes", "Anything else", v.notes.trim() || "Nothing added"],
      ],
    },
  ];

  return (
    <div className="flex flex-col gap-12 pt-6">
      {sections.map(({ step, rows }) => (
        <section key={step} aria-labelledby={`review-${step}`}>
          <div className="flex items-baseline justify-between border-b border-foreground pb-3">
            <h2 id={`review-${step}`} className="text-2xl">
              <span className="mr-3 font-mono text-sm text-muted-foreground">{STEPS[step].id}</span>
              {STEPS[step].title}
            </h2>
            <button
              type="button"
              onClick={() => onEdit(step)}
              className="text-sm underline underline-offset-4 hover:no-underline"
            >
              Edit<span className="sr-only"> {STEPS[step].title}</span>
            </button>
          </div>
          <dl>
            {rows.map(([name, label, value]) => (
              <div
                key={name}
                // Same columns as before (3rem number, then two equal halves), but the
                // number sits inside <dt>: a <dl> group may only hold <dt> and <dd>.
                className="grid gap-1 border-b border-border py-3 text-sm sm:grid-cols-[1fr_calc((100%-6rem)/2)] sm:gap-6"
              >
                <dt className="flex gap-6 text-muted-foreground">
                  <span aria-hidden className="hidden w-12 shrink-0 font-mono text-xs sm:block sm:pt-0.5">
                    {NUMBER[name] ? String(NUMBER[name]).padStart(2, "0") : "—"}
                  </span>
                  {label}
                </dt>
                <dd className="whitespace-pre-wrap">{value}</dd>
              </div>
            ))}
          </dl>
        </section>
      ))}
    </div>
  );
}
