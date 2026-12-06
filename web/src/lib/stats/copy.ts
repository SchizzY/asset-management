import type { FunnelStepCode } from "./types";

export const FUNNEL_LABEL: Record<FunnelStepCode, string> = {
  started: "Opened the questionnaire",
  part_a: "Finished part A: their circumstances",
  part_b: "Finished part B: attitude to risk",
  part_c: "Finished part C: preferences",
  review: "Reached the check-your-answers screen",
  submitted: "Submitted their answers",
};

/** Short names for the rule that capped a profile (codes from api/app/services/scoring.py). */
export const LIMIT_LABEL: Record<string, string> = {
  short_horizon: "Needs the money within 2 years",
  medium_horizon: "Needs the money within 2 to 5 years",
  no_loss: "Can't accept any loss",
  loss_up_to_5: "Accepts at most a 5% loss",
  loss_up_to_15: "Accepts at most a 15% loss",
  sells_all: "Would sell everything after a fall",
  sells_some: "Would sell some after a fall",
  not_buying_dips: "Wouldn't buy more after a fall",
  prefers_portfolio_a: "Picked the steadiest sample portfolio (A)",
  prefers_portfolio_b: "Picked the middle sample portfolio (B)",
  withdrawal_soon: "Plans a large withdrawal soon",
  no_emergency_fund: "Has no emergency savings",
  no_experience: "Has never invested",
  concentrated: "Most of their savings would be in this",
};

export const NO_LIMIT = "Nothing capped it: the score alone decided";

export const REJECT_LABEL: Record<string, string> = {
  empty: "The AI returned nothing",
  too_long: "Too long",
  advice_wording: "Sounded like buy/sell advice",
  unknown_number: "Used a number that isn't in the result",
  unknown_ticker: "Named a fund that isn't in the portfolio",
  other: "Another problem",
};

export const SOURCE_LABEL: Record<string, string> = {
  live: "Live prices from Yahoo",
  snapshot: "Saved prices (Yahoo didn't answer)",
  mixed: "Some live, some saved",
  unavailable: "No prices at all",
};

export const STATUS_LABEL: Record<string, string> = {
  "422": "Answers didn't pass the checks (422)",
  "503": "Database unavailable (503)",
};

export const periodLabel = (days: number | null) =>
  days ? `the last ${days} days` : "all time";
