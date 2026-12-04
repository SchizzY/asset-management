import { cookies } from "next/headers";
import Link from "next/link";
import { lock } from "@/app/stats/actions";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { getStats, periodFrom } from "@/lib/stats/api";
import { STATS_COOKIE, tokenMatches } from "@/lib/stats/token";
import { StatsView } from "./stats-view";
import { UnlockForm } from "./unlock-form";

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

/** The token form, or the numbers once the cookie holds the right token. */
export async function StatsGate({ searchParams }: { searchParams: SearchParams }) {
  const token = (await cookies()).get(STATS_COOKIE)?.value;
  if (!tokenMatches(token)) return <UnlockForm />;

  const days = periodFrom((await searchParams).days);
  const lookup = await getStats(days);
  return (
    <>
      {lookup.kind === "ok" ? (
        <StatsView stats={lookup.stats} />
      ) : (
        <Problem kind={lookup.kind} days={days} />
      )}
      <form action={lock} className="border-t border-border py-8">
        <Button type="submit" variant="outline" className="h-10 px-4">
          Lock this page
        </Button>
      </form>
    </>
  );
}

function Problem({ kind, days }: { kind: "refused" | "unavailable"; days: number | null }) {
  return (
    <div role="alert" className="mb-12 border border-border bg-secondary px-6 py-8">
      <h2 className="text-2xl">We couldn&apos;t load the numbers just now.</h2>
      <p className="mt-3 max-w-xl text-muted-foreground">
        {kind === "refused"
          ? "The service refused the request. STATS_TOKEN must be set to the same value for the website and the API."
          : "The service didn't answer. Nothing is lost: please try again in a moment."}
      </p>
      <Link
        href={days ? `/stats?days=${days}` : "/stats"}
        className="mt-6 inline-block text-sm underline underline-offset-4 hover:no-underline"
      >
        Try again
      </Link>
    </div>
  );
}

export function StatsSkeleton() {
  return (
    <div className="space-y-6 pb-16" aria-hidden>
      <Skeleton className="h-8 w-64" />
      <Skeleton className="h-48 w-full" />
      <Skeleton className="h-32 w-full" />
    </div>
  );
}
