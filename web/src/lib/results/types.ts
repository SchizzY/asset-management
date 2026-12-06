// Shape of GET /assessments/{id} (AssessmentResult in api/app/schemas).

export type Profile =
  | "conservative"
  | "moderately_conservative"
  | "balanced"
  | "growth"
  | "aggressive";

export type BindingLimit = { code: string; maxProfile: Profile; reason: string };

export type Holding = {
  sleeve: string;
  weight: number;
  ticker: string | null; // null: held as plain cash, no fund
  name: string | null;
  expenseRatioPct: number | null;
  filledFrom: string;
  notes: string[];
  initialAmount: number;
  monthlyAmount: number;
};

export type Portfolio = {
  version: string;
  baseCurrency: "USD" | "AED" | "EUR" | "GBP";
  exclusions: string[];
  targetsVariant: "standard" | "capital_preservation";
  cryptoMovedBy: string[];
  fxNote: "fx_none" | "fx_pegged" | "fx_unhedged";
  universeAsOf: string;
  lines: Holding[];
};

export type Metrics = {
  source: "live" | "snapshot" | "unavailable";
  reason: string | null;
  lastClose: number | null;
  lastCloseDate: string | null;
  return1yPct: number | null;
  return3yAnnualisedPct: number | null;
  volatility1yPct: number | null;
  maxDrawdown3yPct: number | null;
  notes: string[];
};

export type MarketData = {
  source: "live" | "snapshot" | "mixed" | "unavailable";
  fetchedAt: string;
  snapshotAsOf: string | null;
  byTicker: Record<string, Metrics>;
};

export type AssessmentResult = {
  id: string;
  createdAt: string;
  profile: Profile;
  scoringVersion: string;
  bindingLimit: BindingLimit | null;
  reasons: string[];
  portfolio: Portfolio;
  marketData: MarketData;
};

/** GET /assessments/{id}/summary. text null: there's no AI summary to show. */
export type Summary = {
  text: string | null;
  model: string | null;
  promptVersion: string | null;
  createdAt: string | null;
};

/** One row of GET /assessments (AssessmentListItem in api/app/schemas). */
export type AssessmentListItem = {
  id: string;
  createdAt: string;
  profile: Profile;
  scoringVersion: string;
  recommendationVersion: string;
};
