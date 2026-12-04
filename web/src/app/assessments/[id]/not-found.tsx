import { PageShell } from "@/components/results/page-shell";
import { StartAgain } from "@/components/results/start-again";

export default function NotFound() {
  return (
    <PageShell>
      <div className="py-16 sm:py-24">
        <p className="mb-3 text-xs tracking-[0.2em] text-muted-foreground uppercase">Not found</p>
        <h1 className="text-4xl sm:text-5xl">We couldn&apos;t find that result.</h1>
        <p className="mt-4 max-w-xl text-muted-foreground">
          The link may be mistyped or incomplete. Results are only reachable through the link you were
          given after submitting.
        </p>
        <div className="mt-8">
          <StartAgain />
        </div>
      </div>
    </PageShell>
  );
}
