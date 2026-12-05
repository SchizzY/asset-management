import { describe, expect, it } from "vitest";
import {
  ASSET_CLASS,
  dataSourceLine,
  historicalFall,
  historyLines,
  mergeLines,
  money,
  priceText,
  wholeSplit,
} from "./copy";
import type { AssessmentResult, Holding, Metrics } from "./types";

const line = (over: Partial<Holding>): Holding => ({
  sleeve: "us_equity",
  weight: 10,
  ticker: "VTI",
  name: "Vanguard Total Stock Market ETF",
  expenseRatioPct: 0.03,
  filledFrom: "us_equity",
  notes: [],
  initialAmount: 1000,
  monthlyAmount: 0,
  ...over,
});

const result = (over: {
  lines?: Holding[];
  currency?: AssessmentResult["portfolio"]["baseCurrency"];
  limit?: string;
  marketData?: Partial<AssessmentResult["marketData"]>;
}): AssessmentResult => ({
  id: "00000000-0000-4000-8000-000000000000",
  createdAt: "2026-12-05T10:00:00Z",
  profile: "moderately_conservative",
  scoringVersion: "scoring_v2",
  bindingLimit: over.limit
    ? { code: over.limit, maxProfile: "moderately_conservative", reason: "Accepts at most a 5% loss in a year." }
    : null,
  reasons: [],
  portfolio: {
    version: "recommendation_v1",
    baseCurrency: over.currency ?? "GBP",
    exclusions: [],
    targetsVariant: "standard",
    cryptoMovedBy: [],
    fxNote: "fx_unhedged",
    universeAsOf: "2026-09-16",
    lines: over.lines ?? [],
  },
  marketData: {
    source: "live",
    fetchedAt: "2026-12-05T10:00:00Z",
    snapshotAsOf: null,
    byTicker: {},
    ...over.marketData,
  },
});

// Intl puts a no-break space between a currency code and the number.
const plain = (s: string) => s.replace(/\u00a0/g, " ");

describe("money", () => {
  it("shows whole units everywhere, like the headline total", () => {
    expect(plain(money(810.27, "AED"))).toBe("AED 810");
    expect(plain(money(75.5, "AED"))).toBe("AED 76");
    expect(plain(money(1500.5, "AED"))).toBe("AED 1,501");
    expect(money(10000, "GBP")).toBe("£10,000");
    expect(money(5, "EUR")).toBe("€5");
  });
});

describe("historicalFall", () => {
  // The brief's figures: 20/80 fell 19%, 60/40 22%, 90/10 32% at worst over ten years.
  it("uses the brief's figure when the mix matches one of its blends", () => {
    expect(historicalFall(20)).toEqual({ low: 19, high: 19, under: false });
    expect(historicalFall(60)).toEqual({ low: 22, high: 22, under: false });
    expect(historicalFall(90)).toEqual({ low: 32, high: 32, under: false });
  });

  it("gives the range of the two nearest blends in between", () => {
    expect(historicalFall(40)).toEqual({ low: 19, high: 22, under: false });
    expect(historicalFall(75)).toEqual({ low: 22, high: 32, under: false });
  });

  it("doesn't claim a figure for fewer shares than the steadiest blend", () => {
    expect(historicalFall(10)).toEqual({ low: 19, high: 19, under: true });
  });

  it("never gives less than the riskiest blend above 90% shares", () => {
    expect(historicalFall(95)).toEqual({ low: 32, high: 32, under: false });
  });
});

describe("historyLines", () => {
  const forty = [
    line({ weight: 40, initialAmount: 16000 }),
    line({ sleeve: "aggregate_bonds", filledFrom: "aggregate_bonds", ticker: "AGG", weight: 60, initialAmount: 24000 }),
  ];

  it("says what a similar mix fell, as history, in percent and on the starting amount", () => {
    const { fall, note } = historyLines(result({ lines: forty }));
    expect(fall).toBe(
      "In the last ten years, stock/bond mixes like this one fell by about 19–22% at their worst, from a high point to a low. On £40,000 that is about £7,600–£8,800.",
    );
    expect(note).toBe("Rounded from ten years of history for similar stock/bond mixes; not a forecast. A future fall could be bigger.");
  });

  it("counts bitcoin with shares", () => {
    const lines = [
      line({ weight: 87, initialAmount: 8700 }),
      line({ sleeve: "crypto", filledFrom: "crypto", ticker: "IBIT", weight: 3, initialAmount: 300 }),
      line({ sleeve: "gold", filledFrom: "gold", ticker: "GLDM", weight: 10, initialAmount: 1000 }),
    ];
    expect(historyLines(result({ lines, currency: "USD" })).fall).toContain("about 32%");
    expect(historyLines(result({ lines, currency: "USD" })).fall).toContain("On US$10,000 that is about US$3,200.");
  });

  it("rounds the amount sensibly for small starting amounts", () => {
    const lines = [line({ weight: 90, initialAmount: 1350.9 }), line({ sleeve: "cash", filledFrom: "cash", ticker: null, weight: 10, initialAmount: 150.1 })];
    expect(plain(historyLines(result({ lines, currency: "AED" })).fall)).toContain("On AED 1,501 that is about AED 480.");
  });

  it("gives one amount, not a range, when both ends round the same", () => {
    const lines = [line({ weight: 40, initialAmount: 4 }), line({ sleeve: "cash", filledFrom: "cash", ticker: null, weight: 60, initialAmount: 6 })];
    expect(historyLines(result({ lines })).fall).toContain("On £10 that is about £2.");
  });

  it("says plainly when the accepted loss is smaller than what the mix has fallen", () => {
    const { capped } = historyLines(result({ lines: forty, limit: "loss_up_to_5" }));
    expect(capped).toBe(
      "That is more than the 5% you said you'd accept. Any mix with shares in it can fall further than that in a bad stretch, which is why we capped your profile here.",
    );
  });

  it("doesn't compare an upper limit with the accepted loss for the most cautious mix", () => {
    const lines = [
      line({ weight: 10, initialAmount: 100 }),
      line({ sleeve: "cash", filledFrom: "cash", ticker: "SGOV", weight: 90, initialAmount: 900 }),
    ];
    const { fall, capped } = historyLines(result({ lines, limit: "no_loss" }));
    expect(fall).toContain("fell by less than 19%");
    expect(capped).toBe("Even a mix this cautious can lose money in a bad stretch, which is why we capped your profile here.");
  });

  it("leaves out an amount that would round to nothing", () => {
    const lines = [line({ weight: 40, initialAmount: 0.4 }), line({ sleeve: "cash", filledFrom: "cash", ticker: null, weight: 60, initialAmount: 0.6 })];
    const { fall } = historyLines(result({ lines }));
    expect(fall).toBe("In the last ten years, stock/bond mixes like this one fell by about 19–22% at their worst, from a high point to a low.");
  });

  it("adds nothing about the cap when another answer set it", () => {
    expect(historyLines(result({ lines: forty, limit: "short_horizon" })).capped).toBeNull();
    expect(historyLines(result({ lines: forty })).capped).toBeNull();
  });
});

describe("mergeLines", () => {
  const sharia = [
    line({ sleeve: "us_equity", ticker: "HLAL", weight: 54, initialAmount: 810.27, monthlyAmount: 54 }),
    line({ sleeve: "intl_developed_equity", filledFrom: "global_equity", ticker: "UMMA", weight: 27, initialAmount: 405.13, monthlyAmount: 27, notes: ["fallback"] }),
    line({ sleeve: "em_equity", filledFrom: "global_equity", ticker: "UMMA", weight: 9, initialAmount: 135.04, monthlyAmount: 9, notes: ["fallback"] }),
    line({ sleeve: "gold", ticker: null, name: null, weight: 5, notes: ["moved_to_cash"] }),
    line({ sleeve: "cash", ticker: null, name: null, weight: 5, notes: ["uninvested_cash"] }),
  ];

  it("shows one row per fund, adding up the parts it covers", () => {
    const rows = mergeLines(sharia);
    expect(rows.map((r) => [r.ticker, r.weight])).toEqual([
      ["HLAL", 54],
      ["UMMA", 36],
      [null, 5],
      [null, 5],
    ]);
    expect(rows[1].initialAmount).toBeCloseTo(540.17);
    expect(rows[1].monthlyAmount).toBe(36);
    expect(rows[1].notes).toEqual(["fallback"]);
    expect(rows[1].covers).toBe("Covers two parts: other developed-market shares 27% and emerging-market shares 9%.");
    expect(rows[0].covers).toBeNull();
  });

  it("keeps a name like 'US shares' readable in the note", () => {
    const rows = mergeLines([
      line({ sleeve: "us_equity", ticker: "VTI", weight: 49 }),
      line({ sleeve: "crypto", filledFrom: "us_equity", ticker: "VTI", weight: 2, notes: ["fallback"] }),
    ]);
    expect(rows[0].covers).toBe("Covers two parts: US shares 49% and bitcoin 2%.");
  });

  it("leaves the stored lines alone", () => {
    mergeLines(sharia);
    expect(sharia).toHaveLength(5);
    expect(sharia[1].weight).toBe(27);
  });
});

describe("dataSourceLine", () => {
  it("gives one date for saved figures and says how old they are", () => {
    const r = result({
      marketData: { source: "snapshot", snapshotAsOf: "2026-09-16", fetchedAt: "2026-12-05T10:00:00Z" },
    });
    expect(dataSourceLine(r)).toBe(
      "Live prices weren't available just now, so these are saved figures from 16 Sept 2026, about 3 months old.",
    );
  });

  it("works the age out from the data", () => {
    const r = result({
      marketData: { source: "mixed", snapshotAsOf: "2026-11-20", fetchedAt: "2026-12-05T10:00:00Z" },
    });
    expect(dataSourceLine(r)).toBe(
      "Fund figures are live where available; the rest are saved figures from 20 Nov 2026, less than a month old.",
    );
  });
});

describe("asset class descriptions", () => {
  it("don't promise gold holds its value", () => {
    expect(ASSET_CLASS.gold.plain).not.toMatch(/hold/i);
    expect(ASSET_CLASS.gold.plain).toMatch(/fall sharply/);
  });
});

describe("wholeSplit", () => {
  it("rounds each row to whole units so the rows add up to the rounded total", () => {
    // Growth, £10 a month: rounded one by one these came to £9.
    const monthly = [4.3, 2.25, 0.75, 1.3, 0.4, 0.3, 0.5, 0.2];
    const split = wholeSplit(monthly);
    expect(split.every(Number.isInteger)).toBe(true);
    expect(split.reduce((a, b) => a + b, 0)).toBe(10);
    // Moderately conservative, £1,003: one by one these came to £1,002.
    const initial = [240.72, 120.36, 40.12, 351.05, 100.3, 100.3, 50.15];
    expect(wholeSplit(initial).reduce((a, b) => a + b, 0)).toBe(1003);
  });

  it("leaves amounts that are already whole alone", () => {
    expect(wholeSplit([9600, 4800, 1600])).toEqual([9600, 4800, 1600]);
  });
});

describe("priceText", () => {
  const m = (over: Partial<Metrics>): Metrics => ({
    source: "live", reason: null, lastClose: 72.31, lastCloseDate: "2026-12-04",
    return1yPct: null, return3yAnnualisedPct: null, volatility1yPct: null, maxDrawdown3yPct: null, notes: [],
    ...over,
  });

  it("gives a price's date only when it differs from the one above the table", () => {
    expect(priceText(m({}), "2026-12-04", null)).toEqual(["$72.31", null]);
    expect(priceText(m({ lastCloseDate: "2026-12-03" }), "2026-12-04", null)).toEqual(["$72.31", "3 Dec 2026"]);
  });

  it("dates a saved price by the saved figures' one date, not a second one", () => {
    const saved = m({ source: "snapshot", lastCloseDate: "2026-09-15" });
    expect(priceText(saved, "2026-12-04", "2026-09-16")).toEqual(["$72.31", "16 Sept 2026 (saved)"]);
  });
});
