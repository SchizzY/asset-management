import { useSyncExternalStore } from "react";
import { cn } from "@/lib/utils";
import { STEPS } from "@/lib/questionnaire/schema";

const STUCK_AFTER_PX = 64;

const subscribeToScroll = (onChange: () => void) => {
  window.addEventListener("scroll", onChange, { passive: true });
  return () => window.removeEventListener("scroll", onChange);
};

const useScrolledPast = (px: number) =>
  useSyncExternalStore(
    subscribeToScroll,
    () => window.scrollY > px,
    () => false,
  );

export function Progress({ step, onJump }: { step: number; onJump?: (s: number) => void }) {
  const items = [...STEPS.map((s) => ({ id: s.id, title: s.title })), { id: "", title: "Review" }];
  const pct = ((step + 1) / items.length) * 100;
  const stuck = useScrolledPast(STUCK_AFTER_PX);

  return (
    <nav
      aria-label="Progress"
      className="sticky top-0 z-10 -mx-6 bg-background px-6 sm:-mx-10 sm:px-10"
    >
      <div
        className={cn(
          "border-b transition-colors",
          stuck ? "border-border" : "border-transparent",
        )}
      >
        <div
          role="progressbar"
          aria-label="Questionnaire progress"
          aria-valuemin={0}
          aria-valuemax={items.length}
          aria-valuenow={step + 1}
          aria-valuetext={`Step ${step + 1} of ${items.length}: ${items[step].title}`}
          className="relative h-px bg-foreground/15"
        >
          <div
            className="absolute inset-y-0 left-0 bg-foreground transition-[width] duration-500 ease-out"
            style={{ width: `${pct}%` }}
          />
        </div>
        <div className="flex items-center justify-between gap-6 py-3">
          <ol className="flex gap-5 text-xs sm:gap-8">
            {items.map((it, i) => {
              const state = i < step ? "done" : i === step ? "current" : "todo";
              return (
                <li key={it.title}>
                  <button
                    type="button"
                    onClick={() => onJump?.(i)}
                    disabled={state !== "done" || !onJump}
                    aria-current={state === "current" ? "step" : undefined}
                    className={cn(
                      "flex items-baseline gap-1.5 disabled:cursor-default",
                      state === "todo" && "text-muted-foreground/70",
                      state === "done" && "text-muted-foreground hover:text-foreground",
                      state === "current" && "font-medium text-foreground",
                    )}
                  >
                    {it.id && <span className="font-mono">{it.id}</span>}
                    <span className={cn(state !== "current" && it.id && "hidden sm:inline")}>
                      {it.title}
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
          <span className="shrink-0 font-mono text-xs text-muted-foreground tabular-nums">
            {step + 1}/{items.length}
          </span>
        </div>
      </div>
    </nav>
  );
}
