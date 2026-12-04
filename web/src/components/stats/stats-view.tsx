import Link from "next/link";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { PROFILE_LABEL } from "@/lib/results/copy";
import { PERIODS } from "@/lib/stats/api";
import {
  FUNNEL_LABEL,
  LIMIT_LABEL,
  NO_LIMIT,
  REJECT_LABEL,
  SOURCE_LABEL,
  STATUS_LABEL,
  periodLabel,
} from "@/lib/stats/copy";
import type { Count, Stats } from "@/lib/stats/types";
import type { Profile } from "@/lib/results/types";

const percent = (v: number | null) => (v === null ? "–" : `${v}%`);

export function StatsView({ stats, basePath = "/stats" }: { stats: Stats; basePath?: string }) {
  const started = stats.funnel[0]?.visits ?? 0;
  const empty = started === 0 && stats.submissions === 0 && stats.summaries.total === 0;
  return (
    <div className="pb-8">
      <Periods days={stats.days} basePath={basePath} />
      <p className="mt-6 text-lg">
        <strong className="font-medium">{stats.submissions}</strong>{" "}
        {stats.submissions === 1 ? "submission" : "submissions"} in {periodLabel(stats.days)}.
      </p>

      {empty ? (
        <div className="my-12 border border-border bg-secondary px-6 py-8">
          <h2 className="text-2xl">Nothing recorded yet</h2>
          <p className="mt-3 max-w-xl text-muted-foreground">
            No one has used the questionnaire in {periodLabel(stats.days)}. Counts appear here as
            soon as someone opens it.
          </p>
        </div>
      ) : (
        <>
          <Funnel stats={stats} />
          <Section
            title="Which risk profiles people get"
            blurb="Out of all submissions in this period."
          >
            <Breakdown
              rows={stats.profiles}
              label={(v) => PROFILE_LABEL[v as Profile] ?? v ?? "Unknown"}
            />
          </Section>
          <Section
            title="What most often holds a profile back"
            blurb="The answer that capped each person's profile below what their score alone would give."
          >
            <Breakdown
              rows={stats.bindingLimits}
              label={(v) => (v ? (LIMIT_LABEL[v] ?? v) : NO_LIMIT)}
            />
          </Section>
          <Summaries stats={stats} />
          <Section
            title="Fund prices: live or saved"
            blurb="Each time a result page is opened, the fund figures come live from Yahoo or, if it doesn't answer, from saved figures."
          >
            <Breakdown rows={stats.marketData} label={(v) => SOURCE_LABEL[v ?? ""] ?? v ?? "Unknown"} />
          </Section>
          <Section
            title="Submissions that failed"
            blurb="Times someone pressed Submit and it didn't go through. Their answers stay saved in their browser, so they can try again."
          >
            <Breakdown
              rows={stats.submitFailures}
              label={(v) => STATUS_LABEL[v ?? ""] ?? `Error ${v}`}
              none="No failed submissions."
            />
          </Section>
        </>
      )}
      <p className="mt-12 text-xs text-muted-foreground">
        Counted at {new Date(stats.generatedAt).toLocaleString("en-GB", { timeZone: "UTC" })} UTC.
      </p>
    </div>
  );
}

function Periods({ days, basePath }: { days: number | null; basePath: string }) {
  const options: { label: string; href: string; value: number | null }[] = [
    ...PERIODS.map((d) => ({ label: `Last ${d} days`, href: `${basePath}?days=${d}`, value: d })),
    { label: "All time", href: basePath, value: null },
  ];
  return (
    <nav aria-label="Period" className="flex flex-wrap gap-2">
      {options.map((o) => (
        <Link
          key={o.label}
          href={o.href}
          // Switching period keeps your place; by default a link jumps to the top.
          scroll={false}
          aria-current={o.value === days ? "page" : undefined}
          className="border border-border px-3 py-1.5 text-sm aria-[current=page]:border-foreground aria-[current=page]:bg-foreground aria-[current=page]:text-background"
        >
          {o.label}
        </Link>
      ))}
    </nav>
  );
}

function Section({
  title,
  blurb,
  children,
}: {
  title: string;
  blurb: string;
  children: React.ReactNode;
}) {
  return (
    <section className="mt-14">
      <h2 className="text-2xl sm:text-3xl">{title}</h2>
      <p className="mt-2 max-w-2xl text-sm text-muted-foreground">{blurb}</p>
      <div className="mt-5">{children}</div>
    </section>
  );
}

function Bar({ pct }: { pct: number | null }) {
  return (
    <div className="h-2 w-full min-w-24 bg-secondary" aria-hidden>
      <div className="h-full bg-foreground" style={{ width: `${Math.min(pct ?? 0, 100)}%` }} />
    </div>
  );
}

function Breakdown({
  rows,
  label,
  none = "Nothing recorded in this period.",
}: {
  rows: Count[];
  label: (value: string | null) => string;
  none?: string;
}) {
  if (rows.length === 0) return <p className="text-sm text-muted-foreground">{none}</p>;
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>What</TableHead>
          <TableHead className="w-1/3">Share</TableHead>
          <TableHead className="text-right">Count</TableHead>
          <TableHead className="text-right">%</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((r) => (
          <TableRow key={r.value ?? "none"}>
            <TableCell className="whitespace-normal">{label(r.value)}</TableCell>
            <TableCell>
              <Bar pct={r.pct} />
            </TableCell>
            <TableCell className="text-right tabular-nums">{r.count}</TableCell>
            <TableCell className="text-right tabular-nums">{percent(r.pct)}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function Funnel({ stats }: { stats: Stats }) {
  const first = stats.funnel[0]?.visits ?? 0;
  return (
    <Section
      title="How far people get"
      blurb="Each visit to the questionnaire, step by step. “Lost” is the share of visits from the step before that stopped there."
    >
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Step</TableHead>
            <TableHead className="w-1/3">Of those who started</TableHead>
            <TableHead className="text-right">Visits</TableHead>
            <TableHead className="text-right">Lost</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {stats.funnel.map((s) => (
            <TableRow key={s.step}>
              <TableCell className="whitespace-normal">{FUNNEL_LABEL[s.step]}</TableCell>
              <TableCell>
                <Bar pct={first ? (100 * s.visits) / first : null} />
              </TableCell>
              <TableCell className="text-right tabular-nums">{s.visits}</TableCell>
              <TableCell className="text-right tabular-nums">{percent(s.dropOffPct)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Section>
  );
}

function Summaries({ stats }: { stats: Stats }) {
  const s = stats.summaries;
  const rows: Count[] =
    s.total === 0
      ? []
      : [
          { value: "Shown", count: s.shown, pct: s.shownPct },
          { value: "Written but held back by our checks", count: s.rejected, pct: s.rejectedPct },
          { value: "Not available (AI off or not answering)", count: s.unavailable, pct: s.unavailablePct },
        ];
  return (
    <Section
      title="The “In plain words” AI summary"
      blurb="Each time a result page asked for its AI summary: was one shown? A summary that fails our checks is never shown."
    >
      <Breakdown rows={rows} label={(v) => v ?? ""} />
      {stats.summaryRejections.length > 0 && (
        <div className="mt-6">
          <h3 className="text-lg">Why summaries were held back</h3>
          <div className="mt-3">
            <Breakdown
              rows={stats.summaryRejections}
              label={(v) => REJECT_LABEL[v ?? ""] ?? v ?? "Unknown"}
            />
          </div>
        </div>
      )}
    </Section>
  );
}
