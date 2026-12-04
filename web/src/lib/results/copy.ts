// Every customer-facing word on the results page comes from here, keyed by the codes the
// API stores. Nothing is generated, so the page can't say anything the record doesn't.

import type { AssessmentResult, Holding, Profile } from "./types";

export const PROFILES: Profile[] = [
  "conservative",
  "moderately_conservative",
  "balanced",
  "growth",
  "aggressive",
];

export const PROFILE_LABEL: Record<Profile, string> = {
  conservative: "Conservative",
  moderately_conservative: "Moderately conservative",
  balanced: "Balanced",
  growth: "Growth",
  aggressive: "Aggressive",
};

export const PROFILE_SUMMARY: Record<Profile, string> = {
  conservative:
    "Keeping what you have comes first. Most of your money goes into bonds and cash, with a small share in company shares.",
  moderately_conservative:
    "Mostly steadier investments, with some company shares for growth. Expect modest ups and downs.",
  balanced:
    "An even mix aimed at growth over time. Expect noticeable ups and downs along the way.",
  growth:
    "Mainly company shares, aimed at long-term growth. Falls of 20% or more can happen and can last a while.",
  aggressive:
    "Almost entirely company shares, for the most long-term growth. Expect large swings in value.",
};

// Why each limit means a safer profile, keyed by the scorer's limit code. "Riskier"
// mixes rise more over the long run but fall harder on the way, so each answer here is
// a reason a big fall would hurt more than usual.
export const LIMIT_WHY: Record<string, string> = {
  short_horizon:
    "Shares can fall 20–30% and take years to recover. With only two years, a fall could land just when you need the money, so we keep it safe.",
  medium_horizon:
    "Two to five years leaves some time to recover from a fall, but not much, so we stop at a middle-risk mix.",
  no_loss: "Riskier mixes almost always have losing years, so the safest mix is the only fit.",
  loss_up_to_5: "Riskier mixes can lose well over 5% in a bad year, beyond what you said you'd accept.",
  loss_up_to_15: "Riskier mixes can lose 20% or more in a bad year, beyond what you said you'd accept.",
  sells_all:
    "Selling after a fall locks the loss in. A steadier mix makes a fall that big much less likely.",
  sells_some:
    "Selling after a fall locks part of the loss in, so we avoid mixes where big falls are common.",
  not_buying_dips:
    "The riskiest mix only suits people who would buy more when prices fall.",
  prefers_portfolio_a:
    "You picked the steadiest sample portfolio, so we don't go far beyond it.",
  prefers_portfolio_b:
    "You picked the middle sample portfolio, so we don't go all the way to the riskiest mix.",
  withdrawal_soon:
    "Taking out a large amount soon could mean selling after a fall, so we keep some steadiness.",
  no_emergency_fund:
    "Without savings to fall back on, you might have to sell after a fall to cover a surprise bill.",
  no_experience:
    "Big swings are hard to sit through the first time, so we don't start you at the riskiest mix.",
  concentrated:
    "With most of your savings in one place, a big fall would hit your overall finances hard.",
};

// ---------- asset classes, for the allocation bar and table grouping ----------

export type AssetClass = "shares" | "bonds" | "cash" | "gold" | "bitcoin";

export const ASSET_CLASS: Record<AssetClass, { label: string; colour: string; plain: string }> = {
  shares: { label: "Shares", colour: "bg-foreground", plain: "Part-ownership of thousands of companies" },
  bonds: { label: "Bonds", colour: "bg-[oklch(0.55_0.07_245)]", plain: "Loans to governments and companies that pay steady income" },
  cash: { label: "Cash", colour: "bg-[oklch(0.82_0.02_95)]", plain: "Very short-term holdings that barely move in value" },
  gold: { label: "Gold", colour: "bg-[oklch(0.76_0.12_85)]", plain: "Tends to hold its value when other things fall" },
  bitcoin: { label: "Bitcoin", colour: "bg-[oklch(0.62_0.16_45)]", plain: "A digital currency whose price swings sharply" },
};

const CLASS_OF_SLEEVE: Record<string, AssetClass> = {
  us_equity: "shares",
  intl_developed_equity: "shares",
  em_equity: "shares",
  global_equity: "shares",
  aggregate_bonds: "bonds",
  inflation_linked: "bonds",
  sukuk: "bonds",
  cash: "cash",
  gold: "gold",
  crypto: "bitcoin",
};

/** What the money is actually in: where it was filled from, not the slot it was meant for. */
export const assetClass = (line: Holding): AssetClass =>
  line.ticker === null ? "cash" : (CLASS_OF_SLEEVE[line.filledFrom] ?? "cash");

export const SLEEVE_LABEL: Record<string, string> = {
  us_equity: "US shares",
  intl_developed_equity: "Other developed-market shares",
  em_equity: "Emerging-market shares",
  aggregate_bonds: "Core bonds",
  inflation_linked: "Inflation-linked bonds",
  cash: "Cash",
  gold: "Gold",
  crypto: "Bitcoin",
};

// ---------- notes on a line ----------

export function lineNotes(line: Holding, exclusions: string[]): string[] {
  const sharia = exclusions.includes("sharia_only");
  return line.notes.map((code) => {
    switch (code) {
      case "fallback":
        if (line.filledFrom === "global_equity")
          return sharia
            ? "There's no Sharia-compliant fund for this region on its own, so this part is in one global Islamic index fund."
            : "There's no suitable fund for this region on its own, so this part is in a global fund.";
        if (line.filledFrom === "sukuk")
          return "Conventional bonds pay interest, so this part is in sukuk: Islamic bonds that share in an asset's income instead.";
        if (line.filledFrom === "us_equity")
          return "No suitable bitcoin fund was available, so this part is in US shares instead.";
        return "Held in a related fund because no direct option was available.";
      case "moved_to_cash":
        return line.sleeve === "gold" && sharia
          ? "Gold funds in our range aren't certified Sharia-compliant, so this part stays as cash."
          : "No suitable fund was available for this part, so it's held as cash instead. That never adds risk.";
      case "uninvested_cash":
        return sharia
          ? "No Sharia-compliant cash fund is available, so this stays as plain cash and earns no return."
          : "No cash fund is available, so this stays as plain cash and earns no return.";
      case "no_esg_option":
        return "There's no ESG version of a fund for this part, so it uses the standard fund.";
      default:
        return "";
    }
  }).filter(Boolean);
}

// ---------- notes on the whole portfolio ----------

export type Notice = { tone: "info" | "warning"; title: string; body: string };

const CRYPTO_MOVED: Record<string, string> = {
  no_crypto: "you asked for no crypto",
  sharia_only: "no bitcoin fund is Sharia-compliant",
  esg_preference: "bitcoin's heavy energy use conflicts with your ESG preference",
};

export function portfolioNotices(r: AssessmentResult): Notice[] {
  const p = r.portfolio;
  const out: Notice[] = [];
  const cautious = r.profile === "conservative" || r.profile === "moderately_conservative";

  if (p.targetsVariant === "capital_preservation") {
    out.push({
      tone: "info",
      title: "Mostly cash, because you need this money soon or can't accept a loss",
      body: "Half of your money is held as cash and only 10% in shares, so a market fall would have little effect on it.",
    });
  }

  if (p.fxNote === "fx_unhedged") {
    out.push({
      tone: cautious ? "warning" : "info",
      title: `These funds are priced in US dollars, not ${p.baseCurrency}`,
      body:
        `Your returns in ${p.baseCurrency} will also rise and fall with the exchange rate. That adds risk even to the bond and cash parts.` +
        (cautious
          ? ` For a cautious portfolio like yours, currency swings (often 7–10% a year) can be larger than the portfolio's own ups and downs.`
          : ""),
    });
  } else if (p.fxNote === "fx_pegged") {
    out.push({
      tone: "info",
      title: "Priced in US dollars",
      body: "The dirham is pegged to the US dollar, so currency moves have little effect today.",
    });
  }

  const btc = p.lines.find((l) => l.filledFrom === "crypto");
  if (btc) {
    out.push({
      tone: "info",
      title: `${btc.weight}% in bitcoin`,
      body: "Bitcoin's price is very volatile and has more than halved before. It's kept small, so even a large fall would have a limited effect on the whole portfolio. Tick \"no crypto\" if you'd rather not hold it.",
    });
  } else if (p.cryptoMovedBy.length) {
    const why = p.cryptoMovedBy.map((c) => CRYPTO_MOVED[c]).filter(Boolean).join(", and ");
    out.push({
      tone: "info",
      title: "No bitcoin",
      body: `Your profile would normally include a small bitcoin share, but ${why}, so that part is in US shares instead.`,
    });
  }

  const sukuk = p.lines.filter((l) => l.ticker === "SPSK").reduce((s, l) => s + l.weight, 0);
  if (sukuk >= 30) {
    out.push({
      tone: "info",
      title: `${sukuk}% in a single sukuk fund`,
      body: "SPSK is the only Sharia-compliant bond fund available, so all of your bond share is in it. It holds many sukuk, but you are relying on one fund.",
    });
  }

  return out;
}

// ---------- formatting ----------

export const money = (amount: number, currency: string) =>
  new Intl.NumberFormat("en-GB", {
    style: "currency",
    currency,
    // Whole amounts without ".00"; pennies only when there are some.
    minimumFractionDigits: Number.isInteger(amount) || amount >= 1000 ? 0 : 2,
    maximumFractionDigits: amount >= 1000 ? 0 : 2,
  }).format(amount);

/** A fund's share price. Every fund in the list is US-listed, so prices are in dollars. */
export const usd = (v: number | null | undefined) =>
  v === null || v === undefined
    ? "—"
    : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(v);

export const pct = (v: number | null | undefined, { sign = false } = {}) =>
  v === null || v === undefined
    ? "—"
    : `${sign && v > 0 ? "+" : ""}${v.toLocaleString("en-GB", { maximumFractionDigits: 2 })}%`;

export const day = (iso: string | null) =>
  iso
    ? new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso).toLocaleDateString("en-GB", {
        day: "numeric",
        month: "short",
        year: "numeric",
        timeZone: "UTC",
      })
    : "—";

export function dataSourceLine(r: AssessmentResult): string {
  const md = r.marketData;
  const snap = md.snapshotAsOf ? `saved figures from ${day(md.snapshotAsOf)}` : "saved figures";
  switch (md.source) {
    case "live":
      return `Fund figures are live, fetched ${day(md.fetchedAt)}.`;
    case "mixed":
      return `Fund figures are live where available; the rest are ${snap}.`;
    case "snapshot":
      return `Live prices weren't available just now, so fund figures are ${snap}.`;
    default:
      return "Fund figures aren't available right now.";
  }
}
