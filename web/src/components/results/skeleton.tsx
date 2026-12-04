import { Skeleton } from "@/components/ui/skeleton";

export function ResultSkeleton() {
  return (
    <div className="py-12 sm:py-16" aria-busy="true" aria-live="polite">
      <p className="mb-4 text-xs tracking-[0.2em] text-muted-foreground uppercase">
        Preparing your result…
      </p>
      <Skeleton className="h-14 w-2/3" />
      <Skeleton className="mt-6 h-5 w-full max-w-2xl" />
      <Skeleton className="mt-2 h-5 w-1/2" />
      <Skeleton className="mt-10 h-2 w-full" />
      <Skeleton className="mt-16 h-40 w-full" />
    </div>
  );
}
