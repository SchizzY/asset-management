"use client";

import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";

/** Shown instead of a result when this client has opened too many results in a minute. */
export function RateLimited() {
  const router = useRouter();
  return (
    <div className="py-16 sm:py-24">
      <p className="mb-3 text-xs tracking-[0.2em] text-muted-foreground uppercase">Too many requests</p>
      <h1 className="text-4xl sm:text-5xl">Please wait a minute.</h1>
      <p className="mt-4 max-w-xl text-muted-foreground">
        Results were opened too many times in a short while. Your answers and result are saved.
        Please wait a minute and try again.
      </p>
      <Button type="button" className="mt-8 h-11 px-6" onClick={() => router.refresh()}>
        Try again
      </Button>
    </div>
  );
}
