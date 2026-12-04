// Questionnaire fields and options, transcribed from the brief (docs/brief.md, Stage 1).
// Values are stable machine ids: they are what gets stored and scored.
// Labels are display copy and can be reworded freely without touching scoring.

export type Option<V extends string = string> = {
  value: V;
  label: string;
  hint?: string;
};

const opts = <const V extends string>(o: readonly Option<V>[]) => o;

// ---------- Section A — Risk capacity ----------

export const HORIZON = opts([
  { value: "lt_2y", label: "Under 2 years" },
  { value: "2_5y", label: "2–5 years" },
  { value: "5_10y", label: "5–10 years" },
  { value: "10y_plus", label: "10+ years" },
]);

export const EMERGENCY_FUND = opts([
  { value: "none", label: "None" },
  { value: "lt_3m", label: "Under 3 months" },
  { value: "3_6m", label: "3–6 months" },
  { value: "6m_plus", label: "6+ months of expenses" },
]);

export const INCOME_STABILITY = opts([
  { value: "salaried", label: "Salaried" },
  { value: "variable", label: "Variable or commission" },
  { value: "self_employed", label: "Self-employed" },
  { value: "no_earned_income", label: "No earned income" },
]);

export const LIQUID_NET_WORTH_SHARE = opts([
  { value: "lt_10", label: "Under 10%" },
  { value: "10_25", label: "10–25%" },
  { value: "25_50", label: "25–50%" },
  { value: "gt_50", label: "Over 50%" },
]);

export const YES_NO = opts([
  { value: "yes", label: "Yes" },
  { value: "no", label: "No" },
]);

// ---------- Section B — Risk tolerance ----------

export const PRIMARY_GOAL = opts([
  { value: "capital_preservation", label: "Capital preservation" },
  { value: "income", label: "Income" },
  { value: "balanced_growth", label: "Balanced growth" },
  { value: "aggressive_growth", label: "Aggressive growth" },
]);

export const DRAWDOWN_REACTION = opts([
  { value: "sell_all", label: "Sell everything" },
  { value: "sell_some", label: "Sell some" },
  { value: "hold", label: "Hold" },
  { value: "buy_more", label: "Buy more" },
]);

export const MAX_LOSS = opts([
  { value: "0", label: "0%" },
  { value: "-5", label: "−5%" },
  { value: "-15", label: "−15%" },
  { value: "-30_plus", label: "−30% or more" },
]);

// Presented exactly as given in the brief.
export const PORTFOLIO_PREFERENCE = opts([
  { value: "A", label: "A", hint: "5% a year, worst fall from peak −19%" },
  { value: "B", label: "B", hint: "10% a year, worst fall from peak −22%" },
  { value: "C", label: "C", hint: "15% a year, worst fall from peak −32%" },
]);

export const PORTFOLIO_FIGURES: Record<
  (typeof PORTFOLIO_PREFERENCE)[number]["value"],
  { annual: number; worstFall: number; blend: string }
> = {
  A: { annual: 5, worstFall: -19, blend: "20/80" },
  B: { annual: 10, worstFall: -22, blend: "60/40" },
  C: { annual: 15, worstFall: -32, blend: "90/10" },
};

export const PORTFOLIO_FOOTNOTE =
  "Rounded from historical figures for annually rebalanced 20/80, 60/40 and 90/10 stock-bond blends over the last ten years. The loss figure is the deepest peak-to-trough fall in that period. This is history, not a forecast.";

export const EXPERIENCE = opts([
  { value: "none", label: "None" },
  { value: "funds_only", label: "Funds only" },
  { value: "stocks_etfs", label: "Individual stocks and ETFs" },
  { value: "derivatives_leverage", label: "Derivatives or leverage" },
]);

// ---------- Section C — Constraints ----------

export const BASE_CURRENCY = opts([
  { value: "USD", label: "USD" },
  { value: "AED", label: "AED" },
  { value: "EUR", label: "EUR" },
  { value: "GBP", label: "GBP" },
]);

export const EXCLUSIONS = opts([
  { value: "none", label: "None" },
  { value: "no_crypto", label: "No crypto" },
  { value: "sharia_only", label: "Sharia-compliant only" },
  { value: "esg_preference", label: "ESG preference" },
]);

export const values = <V extends string>(o: readonly { value: V }[]) =>
  o.map((x) => x.value) as [V, ...V[]];

export const labelOf = (o: readonly Option[], v: string | undefined | null) =>
  o.find((x) => x.value === v)?.label ?? "—";
