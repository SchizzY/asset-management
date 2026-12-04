import { cookies, headers } from "next/headers";
import Link from "next/link";
import { lock } from "@/app/stats/actions";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { currentAdmin } from "@/lib/admin/role";
import { getStats, periodFrom, type StatsAccess } from "@/lib/stats/api";
import { STATS_COOKIE, tokenMatches } from "@/lib/stats/token";
import { StatsView } from "./stats-view";
import { UnlockForm } from "./unlock-form";

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

/** Admins see the numbers straight away. Anyone else gets the token form, or the
 * numbers once the cookie holds the right token. */
export async function StatsGate({ searchParams }: { searchParams: SearchParams }) {
  const adminId = await currentAdmin(await headers());
  if (adminId) return <StatsNumbers searchParams={searchParams} access={{ adminId }} basePath="/stats" />;

  const token = (await cookies()).get(STATS_COOKIE)?.value;
  if (!tokenMatches(token)) return <UnlockForm />;
  return (
    <>
      <StatsNumbers searchParams={searchParams} access="stats-token" basePath="/stats" />
      <form action={lock} className="border-t border-border py-8">
        <Button type="submit" variant="outline" className="h-10 px-4">
          Lock this page
        </Button>
      </form>
    </>
  );
}

/** The numbers for `?days=`, or what went wrong. Only call once access is checked. */
export async function StatsNumbers({
  searchParams,
  access,
  basePath,
}: {
  searchParams: SearchParams;
  access: StatsAccess;
  basePath: "/stats" | "/admin";
}) {
  const days = periodFrom((await searchParams).days);
  const lookup = await getStats(days, access);
  return lookup.kind === "ok" ? (
    <StatsView stats={lookup.stats} basePath={basePath} />
  ) : (
    <Problem kind={lookup.kind} days={days} basePath={basePath} admin={access !== "stats-token"} />
  );
}

function Problem({
  kind,
  days,
  basePath,
  admin,
}: {
  kind: "refused" | "unavailable";
  days: number | null;
  basePath: string;
  admin: boolean;
}) {
  return (
    <div role="alert" className="mb-12 border border-border bg-secondary px-6 py-8">
      <h2 className="text-2xl">We couldn&apos;t load the numbers just now.</h2>
      <p className="mt-3 max-w-xl text-muted-foreground">
        {kind === "unavailable"
          ? "The service didn't answer. Nothing is lost: please try again in a moment."
          : admin
            ? "The service didn't accept the admin check. AUTH_ISSUER in the API must equal the website's BETTER_AUTH_URL."
            : "The service refused the request. STATS_TOKEN must be set to the same value for the website and the API."}
      </p>
      <Link
        href={days ? `${basePath}?days=${days}` : basePath}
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
