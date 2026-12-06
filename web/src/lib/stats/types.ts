// GET /stats (StatsOut in api/app/schemas).

export type FunnelStepCode = "started" | "part_a" | "part_b" | "part_c" | "review" | "submitted";

export type FunnelStep = { step: FunnelStepCode; visits: number; dropOffPct: number | null };

export type Count = { value: string | null; count: number; pct: number | null };

export type Stats = {
  days: number | null;
  generatedAt: string;
  submissions: number;
  funnel: FunnelStep[];
  profiles: Count[];
  bindingLimits: Count[];
  summaries: {
    total: number;
    shown: number;
    rejected: number;
    unavailable: number;
    shownPct: number | null;
    rejectedPct: number | null;
    unavailablePct: number | null;
  };
  summaryRejections: Count[];
  marketData: Count[];
  submitFailures: Count[];
};
