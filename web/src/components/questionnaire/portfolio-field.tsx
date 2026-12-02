"use client";

import type { FieldError, UseFormReturn } from "react-hook-form";
import {
  PORTFOLIO_FIGURES,
  PORTFOLIO_FOOTNOTE,
  PORTFOLIO_PREFERENCE,
} from "@/lib/questionnaire/options";
import type { QuestionnaireValues } from "@/lib/questionnaire/schema";
import { Question } from "./fields";

const DEEPEST = 35; // scale for the drawdown bar, in percent

export function PortfolioPreferenceField({
  form,
  n,
}: {
  form: UseFormReturn<QuestionnaireValues>;
  n: number;
}) {
  const error = form.formState.errors.portfolioPreference as FieldError | undefined;
  return (
    <Question
      n={n}
      name="portfolioPreference"
      label="Portfolio preference"
      description="Choose one of the three below."
      error={error}
    >
      <div className="grid gap-2 sm:grid-cols-3">
        {PORTFOLIO_PREFERENCE.map((o) => {
          const f = PORTFOLIO_FIGURES[o.value];
          return (
            <label
              key={o.value}
              className="flex cursor-pointer flex-col gap-5 border border-border bg-background p-5 transition-colors hover:border-foreground/40 has-[:checked]:border-foreground has-[:checked]:bg-secondary has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ring"
            >
              <span className="flex items-center justify-between">
                <span className="font-heading text-3xl">{o.label}</span>
                <input
                  type="radio"
                  value={o.value}
                  aria-label={`${o.label} — ${o.hint}`}
                  className="size-4 shrink-0 cursor-pointer appearance-none rounded-full border border-input bg-background transition-[border-width,border-color] checked:border-[5px] checked:border-foreground focus-visible:outline-none"
                  {...form.register("portfolioPreference")}
                />
              </span>
              <span className="text-sm leading-snug">{o.hint}</span>
              <span className="flex flex-col gap-3 border-t border-border pt-4 text-xs text-muted-foreground">
                <span className="flex items-baseline justify-between">
                  <span>A year</span>
                  <span className="font-mono text-sm text-foreground tabular-nums">
                    {f.annual}%
                  </span>
                </span>
                <span className="flex flex-col gap-1.5">
                  <span className="flex items-baseline justify-between">
                    <span>Worst fall from peak</span>
                    <span className="font-mono text-sm text-foreground tabular-nums">
                      −{Math.abs(f.worstFall)}%
                    </span>
                  </span>
                  <span aria-hidden className="h-1 w-full bg-muted">
                    <span
                      className="block h-full bg-foreground/70"
                      style={{ width: `${(Math.abs(f.worstFall) / DEEPEST) * 100}%` }}
                    />
                  </span>
                </span>
              </span>
            </label>
          );
        })}
      </div>
      <p className="mt-4 max-w-2xl text-xs leading-relaxed text-muted-foreground">
        {PORTFOLIO_FOOTNOTE}
      </p>
    </Question>
  );
}
