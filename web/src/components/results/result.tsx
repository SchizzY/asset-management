import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";
import { getAssessment } from "@/lib/results/api";
import { signInHref } from "@/lib/safe-next";
import { NOT_ADVICE } from "@/components/site-header";
import {
  ASSET_CLASS,
  PROFILES,
  PROFILE_LABEL,
  PROFILE_SUMMARY,
  SLEEVE_LABEL,
  assetClass,
  dataSourceLine,
  day,
  FIGURE_MEANS,
  historyLines,
  LIMIT_WHY,
  lineNotes,
  mergeLines,
  money,
  wholeSplit,
  pct,
  usd,
  portfolioNotices,
  type AssetClass,
  type DisplayLine,
} from "@/lib/results/copy";
import type { AssessmentResult, Holding, Metrics, Profile } from "@/lib/results/types";
import { AiSummary, AiSummarySkeleton } from "./ai-summary";
import { RateLimited } from "./rate-limited";
import { StartAgain } from "./start-again";

export async function Result({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const lookup = await getAssessment(id);
  if (lookup.kind === "signed_out") redirect(signInHref(`/assessments/${id}`));
  if (lookup.kind === "not_found") notFound();
  if (lookup.kind === "rate_limited") return <RateLimited />;
  const r = lookup.result;

  return (
    <article className="pb-16">
      <ProfileHeader r={r} />
      <Why r={r} />
      <Allocation r={r} />
      <Holdings r={r} />
      <Notices r={r} />
      <Suspense fallback={<AiSummarySkeleton />}>
        <AiSummary params={params} />
      </Suspense>
      <section className="mt-14 flex flex-wrap items-center justify-between gap-4 border-t border-border pt-8">
        <p className="max-w-xl text-xs leading-relaxed text-muted-foreground">
          Assessed {day(r.createdAt)} · scoring {r.scoringVersion} · portfolio {r.portfolio.version}{" "}
          · reference {r.id.slice(0, 8)}. Your answers and this result are stored and can&apos;t be
          changed. To get a different result, start a new questionnaire.
        </p>
        <StartAgain />
      </section>
    </article>
  );
}

// ---------- 1. the profile ----------

function ProfileHeader({ r }: { r: AssessmentResult }) {
  return (
    <section className="py-12 sm:py-16" aria-labelledby="profile">
      <p className="mb-4 text-xs tracking-[0.2em] text-muted-foreground uppercase">
        Your risk profile
      </p>
      <h1 id="profile" className="text-5xl leading-[1.05] sm:text-6xl">
        {PROFILE_LABEL[r.profile]}
      </h1>
      <p className="mt-5 max-w-2xl text-lg leading-relaxed text-muted-foreground">
        {PROFILE_SUMMARY[r.profile]}
      </p>
      <p className="mt-4 text-sm text-muted-foreground">
        <span className="font-medium text-foreground">{NOT_ADVICE}</span> Nothing here is a
        recommendation to buy or sell.
      </p>
      <ProfileScale profile={r.profile} />
    </section>
  );
}

function ProfileScale({ profile }: { profile: Profile }) {
  const at = PROFILES.indexOf(profile);
  return (
    <ol
      className="mt-10 grid grid-cols-5 gap-1"
      aria-label={`Profile ${at + 1} of 5, from lowest to highest risk`}
    >
      {PROFILES.map((p, i) => (
        <li key={p} aria-current={i === at ? "step" : undefined}>
          <div className={`h-2 ${i === at ? "bg-foreground" : i < at ? "bg-foreground/30" : "bg-muted"}`} />
          <span
            className={`mt-2 block text-[11px] leading-tight sm:text-xs ${
              i === at ? "font-medium text-foreground" : "text-muted-foreground"
            }`}
          >
            {PROFILE_LABEL[p]}
          </span>
        </li>
      ))}
    </ol>
  );
}

// ---------- 2. why ----------

function Why({ r }: { r: AssessmentResult }) {
  const [scoreLine] = r.reasons;
  return (
    <section className="border-t border-foreground py-10" aria-labelledby="why">
      <h2 id="why" className="mb-6 text-2xl">
        Why this profile
      </h2>
      <div className="grid gap-8 md:grid-cols-2">
        <div className="space-y-4 text-sm leading-relaxed">
          <p>
            We looked at two things: how much risk you can <em>afford</em> (your time horizon,
            savings cushion, income and how much of your wealth this is) and how much risk
            you&apos;re <em>comfortable</em> with (how you&apos;d react to falls and the losses you
            could accept). The more cautious of the two counts for more.
          </p>
          <details className="group text-muted-foreground">
            <summary className="cursor-pointer underline underline-offset-4 hover:no-underline">
              The numbers behind it
            </summary>
            <p className="mt-3 font-mono text-xs leading-relaxed">{scoreLine}</p>
          </details>
        </div>
        {r.bindingLimit ? (
          <div className="border border-foreground p-5">
            <p className="mb-2 text-xs tracking-[0.15em] uppercase">One answer set the limit</p>
            <p className="text-sm leading-relaxed">
              Your scores alone pointed higher, but one of your answers means we cap your profile at{" "}
              <strong>{PROFILE_LABEL[r.bindingLimit.maxProfile]}</strong>:
            </p>
            <p className="mt-3 font-heading text-xl">{r.bindingLimit.reason}</p>
            {LIMIT_WHY[r.bindingLimit.code] ? (
              <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
                <span className="text-foreground">Why: </span>
                {LIMIT_WHY[r.bindingLimit.code]}
              </p>
            ) : null}
          </div>
        ) : (
          <div className="border border-border p-5 text-sm leading-relaxed text-muted-foreground">
            Your profile comes straight from your scores. None of your answers needed to lower it.
          </div>
        )}
      </div>
    </section>
  );
}

// ---------- 3. allocation ----------

function byClass(lines: Holding[]): [AssetClass, number][] {
  const totals = new Map<AssetClass, number>();
  for (const l of lines) totals.set(assetClass(l), (totals.get(assetClass(l)) ?? 0) + l.weight);
  return (Object.keys(ASSET_CLASS) as AssetClass[])
    .filter((c) => totals.get(c))
    .map((c) => [c, Math.round((totals.get(c) ?? 0) * 10) / 10]);
}

function Allocation({ r }: { r: AssessmentResult }) {
  const classes = byClass(r.portfolio.lines);
  const total = r.portfolio.lines.reduce((s, l) => s + l.initialAmount, 0);
  const monthly = r.portfolio.lines.reduce((s, l) => s + l.monthlyAmount, 0);
  const fee = r.portfolio.lines.reduce((s, l) => s + (l.weight * (l.expenseRatioPct ?? 0)) / 100, 0);
  const cur = r.portfolio.baseCurrency;
  const history = historyLines(r);
  return (
    <section className="border-t border-foreground py-10" aria-labelledby="mix">
      <div className="mb-6 flex flex-wrap items-baseline justify-between gap-4">
        <h2 id="mix" className="text-2xl">
          The suggested mix
        </h2>
        <p className="text-sm text-muted-foreground">
          {money(total, cur)}
          {monthly > 0 && <> + {money(monthly, cur)} a month</>} · average fee{" "}
          {fee.toFixed(2)}% a year
        </p>
      </div>
      <div className="flex h-4 w-full overflow-hidden" role="img" aria-label={classes.map(([c, w]) => `${ASSET_CLASS[c].label} ${w}%`).join(", ")}>
        {classes.map(([c, w]) => (
          <div key={c} className={ASSET_CLASS[c].colour} style={{ width: `${w}%` }} />
        ))}
      </div>
      <ul className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {classes.map(([c, w]) => (
          <li key={c} className="flex gap-3">
            <span className={`mt-1.5 size-2.5 shrink-0 ${ASSET_CLASS[c].colour}`} aria-hidden />
            <span className="text-sm">
              <span className="font-medium tabular-nums">{w}%</span> {ASSET_CLASS[c].label}
              <span className="block text-xs text-muted-foreground">{ASSET_CLASS[c].plain}</span>
            </span>
          </li>
        ))}
      </ul>
      <div className="mt-8 max-w-2xl border-l-2 border-foreground pl-4 text-sm leading-relaxed">
        <p>
          {history.fall}
          {history.capped && <> {history.capped}</>}
        </p>
        <p className="mt-1 text-xs text-muted-foreground">{history.note}</p>
      </div>
    </section>
  );
}

// ---------- 4. the funds ----------

/** The day most prices are from, so it can be said once instead of on every row. */
function priceDay(r: AssessmentResult): string | null {
  const counts = new Map<string, number>();
  for (const m of Object.values(r.marketData.byTicker)) {
    if (m.lastCloseDate) counts.set(m.lastCloseDate, (counts.get(m.lastCloseDate) ?? 0) + 1);
  }
  return [...counts].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
}

/** Price, with its date only when it differs from the one stated above the table. */
function priceText(m: Metrics | undefined, common: string | null): [string, string | null] {
  return [usd(m?.lastClose), m?.lastCloseDate && m.lastCloseDate !== common ? day(m.lastCloseDate) : null];
}

function Holdings({ r }: { r: AssessmentResult }) {
  const cur = r.portfolio.baseCurrency;
  const md = r.marketData.byTicker;
  const common = priceDay(r);
  const merged = mergeLines(r.portfolio.lines);
  // Whole units that add up to the headline; a row whose monthly share rounds to nothing shows none.
  const initial = wholeSplit(merged.map((l) => l.initialAmount));
  const monthly = wholeSplit(merged.map((l) => l.monthlyAmount));
  const rows = merged.map((l, i) => ({ ...l, initialAmount: initial[i], monthlyAmount: monthly[i] }));
  // Saved figures give their own date; a second, slightly different price date only confuses.
  const priceOn = common && r.marketData.source !== "snapshot" ? `, on ${day(common)}` : "";
  return (
    <section className="border-t border-foreground py-10" aria-labelledby="funds">
      <h2 id="funds" className="mb-2 text-2xl">
        The funds
      </h2>
      <p className="mb-3 max-w-2xl text-sm text-muted-foreground">
        One low-cost index fund for each part. The figures describe the past year or three; they
        are not a forecast. Prices are the last close of one share, in US dollars{priceOn}.{" "}
        {dataSourceLine(r)}
      </p>
      <p className="mb-6 max-w-2xl text-sm text-muted-foreground">
        <span className="text-foreground">Typical swing:</span> {FIGURE_MEANS.swing}.{" "}
        <span className="text-foreground">Worst fall:</span> {FIGURE_MEANS.worstFall}.
      </p>
      <ul className="divide-y divide-border border-y border-foreground md:hidden">
        {rows.map((l) => (
          <HoldingCard key={l.sleeve} line={l} r={r} />
        ))}
      </ul>
      <div className="hidden md:block">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-foreground text-left text-xs whitespace-nowrap text-muted-foreground">
              <th className="py-2 pr-4 font-normal">Fund</th>
              <th className="py-2 pr-4 text-right font-normal">Share</th>
              <th className="py-2 pr-4 text-right font-normal">Amount</th>
              <th className="py-2 pr-4 text-right font-normal">Fee / yr</th>
              <th className="py-2 pr-4 text-right font-normal" title="Last closing price of one share, in US dollars">
                Price
              </th>
              <th className="py-2 pr-4 text-right font-normal">Last year</th>
              <th className="py-2 pr-4 text-right font-normal">3 yrs, per yr</th>
              <th className="py-2 pr-4 text-right font-normal" title={FIGURE_MEANS.swing}>
                Typical swing
              </th>
              <th className="py-2 text-right font-normal" title={FIGURE_MEANS.worstFall}>
                Worst fall
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((l) => {
              const m = l.ticker ? md[l.ticker] : undefined;
              const notes = lineNotes(l, r.portfolio.exclusions);
              const young = m?.notes.includes("history_under_3y");
              return (
                <tr key={l.sleeve} className="border-b border-border align-top">
                  <td className="py-3 pr-4">
                    <span className="block text-xs text-muted-foreground">{sleeveLabel(l)}</span>
                    {l.ticker ? (
                      <>
                        <span className="font-medium">{l.ticker}</span>{" "}
                        <span className="text-muted-foreground">{l.name}</span>
                      </>
                    ) : (
                      <span className="font-medium">Held as cash</span>
                    )}
                    {[l.covers, ...notes].filter(Boolean).map((n) => (
                      <span key={n} className="mt-1 block max-w-md text-xs text-muted-foreground">
                        {n}
                      </span>
                    ))}
                  </td>
                  <td className="py-3 pr-4 text-right tabular-nums">{l.weight}%</td>
                  <td className="py-3 pr-4 text-right tabular-nums">
                    {money(l.initialAmount, cur)}
                    {l.monthlyAmount > 0 && (
                      <span className="block text-xs whitespace-nowrap text-muted-foreground">+{money(l.monthlyAmount, cur)}/mo</span>
                    )}
                  </td>
                  <td className="py-3 pr-4 text-right tabular-nums">{pct(l.expenseRatioPct)}</td>
                  <td className="py-3 pr-4 text-right tabular-nums">
                    {l.ticker && priceText(m, common)[0]}
                    {l.ticker && priceText(m, common)[1] && (
                      <span className="block text-xs text-muted-foreground">{priceText(m, common)[1]}</span>
                    )}
                  </td>
                  <td className="py-3 pr-4 text-right tabular-nums">{pct(m?.return1yPct, { sign: true })}</td>
                  <td className="py-3 pr-4 text-right tabular-nums">
                    {young ? (
                      <span className="text-xs text-muted-foreground" title="This fund is less than three years old">
                        too new
                      </span>
                    ) : (
                      pct(m?.return3yAnnualisedPct, { sign: true })
                    )}
                  </td>
                  <td className="py-3 pr-4 text-right tabular-nums">{pct(m?.volatility1yPct)}</td>
                  <td className="py-3 text-right tabular-nums">{pct(m?.maxDrawdown3yPct)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** A row for a fund covering several parts is labelled by what it holds; its note lists the parts. */
const sleeveLabel = (l: DisplayLine) =>
  l.covers ? ASSET_CLASS[assetClass(l)].label : (SLEEVE_LABEL[l.sleeve] ?? l.sleeve);

// ---------- 5. things to know ----------

function Notices({ r }: { r: AssessmentResult }) {
  const notices = portfolioNotices(r);
  return (
    <section className="border-t border-foreground py-10" aria-labelledby="know">
      <h2 id="know" className="mb-6 text-2xl">
        Things to know
      </h2>
      <ul className="grid gap-4 md:grid-cols-2">
        {notices.map((n) => (
          <li
            key={n.title}
            className={`border p-5 text-sm leading-relaxed ${
              n.tone === "warning" ? "border-foreground bg-secondary" : "border-border"
            }`}
          >
            <p className="mb-1 font-medium">{n.title}</p>
            <p className="text-muted-foreground">{n.body}</p>
          </li>
        ))}
        <li className="border border-border p-5 text-sm leading-relaxed">
          <p className="mb-1 font-medium">Past figures aren&apos;t a forecast</p>
          <p className="text-muted-foreground">
            Returns, swings and falls above, and the sample portfolios in the questionnaire, describe
            what happened before. Your investments can fall as well as rise, and you may get back
            less than you put in. This is a demonstration, not financial advice.
          </p>
        </li>
      </ul>
    </section>
  );
}

function HoldingCard({ line: l, r }: { line: DisplayLine; r: AssessmentResult }) {
  const cur = r.portfolio.baseCurrency;
  const m = l.ticker ? r.marketData.byTicker[l.ticker] : undefined;
  const young = m?.notes.includes("history_under_3y");
  const figures: [string, string][] = l.ticker
    ? [
        ["Fee / yr", pct(l.expenseRatioPct)],
        ["Price", priceText(m, priceDay(r)).filter(Boolean).join(" on ")],
        ["Last year", pct(m?.return1yPct, { sign: true })],
        ["3 yrs, per yr", young ? "too new" : pct(m?.return3yAnnualisedPct, { sign: true })],
        ["Typical swing", pct(m?.volatility1yPct)],
        ["Worst fall", pct(m?.maxDrawdown3yPct)],
      ]
    : [];
  return (
    <li className="py-4">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <span className="block text-xs text-muted-foreground">{sleeveLabel(l)}</span>
          <span className="font-medium">{l.ticker ?? "Held as cash"}</span>
          {l.name && <span className="block text-sm text-muted-foreground">{l.name}</span>}
        </div>
        <div className="shrink-0 text-right tabular-nums">
          <span className="block font-medium">{l.weight}%</span>
          <span className="block text-sm">{money(l.initialAmount, cur)}</span>
          {l.monthlyAmount > 0 && (
            <span className="block text-xs whitespace-nowrap text-muted-foreground">+{money(l.monthlyAmount, cur)}/mo</span>
          )}
        </div>
      </div>
      {figures.length > 0 && (
        <dl className="mt-3 grid grid-cols-3 gap-x-4 gap-y-2 text-xs">
          {figures.map(([k, v]) => (
            <div key={k}>
              <dt className="text-muted-foreground">{k}</dt>
              <dd className="tabular-nums">{v}</dd>
            </div>
          ))}
        </dl>
      )}
      {[l.covers, ...lineNotes(l, r.portfolio.exclusions)].filter(Boolean).map((n) => (
        <p key={n} className="mt-2 text-xs text-muted-foreground">
          {n}
        </p>
      ))}
    </li>
  );
}
