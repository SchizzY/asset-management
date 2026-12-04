"use client";

import { PageShell } from "@/components/results/page-shell";
import { Button } from "@/components/ui/button";

export default function ResultError({ retry }: { error: Error; retry: () => void }) {
  return (
    <PageShell>
      <div className="py-16 sm:py-24">
        <p className="mb-3 text-xs tracking-[0.2em] text-muted-foreground uppercase">Temporarily unavailable</p>
        <h1 className="text-4xl sm:text-5xl">We couldn&apos;t load your result just now.</h1>
        <p className="mt-4 max-w-xl text-muted-foreground">
          Your answers and result are saved. Please try again in a moment.
        </p>
        <Button
          type="button"
          className="mt-8 h-11 px-6"
          onClick={() => retry()}
        >
          Try again
        </Button>
      </div>
    </PageShell>
  );
}
