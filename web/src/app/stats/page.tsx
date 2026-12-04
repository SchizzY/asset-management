import type { Metadata } from "next";
import { Suspense } from "react";
import { PageShell } from "@/components/results/page-shell";
import { StatsGate, StatsSkeleton } from "@/components/stats/stats-gate";

export const metadata: Metadata = {
  title: "Usage · Asset Management",
  robots: { index: false, follow: false },
};

// Off (404) unless STATS_TOKEN is set: see src/proxy.ts.
export default function StatsPage(props: PageProps<"/stats">) {
  return (
    <PageShell>
      <section className="pt-12 pb-6 sm:pt-16">
        <p className="mb-4 text-xs tracking-[0.2em] text-muted-foreground uppercase">For the team</p>
        <h1 className="text-4xl sm:text-5xl">How Asset Management is being used</h1>
        <p className="mt-4 max-w-2xl text-muted-foreground">
          Counts of what people did and where things went wrong. Only counts are kept:
          never anyone&apos;s answers, notes or details.
        </p>
      </section>
      <Suspense fallback={<StatsSkeleton />}>
        <StatsGate searchParams={props.searchParams} />
      </Suspense>
    </PageShell>
  );
}
