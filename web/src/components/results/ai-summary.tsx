import { getSummary } from "@/lib/results/api";
import { day } from "@/lib/results/copy";

// "In plain words": an AI model's short reading of the result above, written once
// from facts our code calculated and checked before it is shown (api/app/services/summary.py).
// It streams in after the rest of the page; if there is none, the section is absent.

export async function AiSummary({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const summary = await getSummary(id);
  if (!summary?.text) return null;
  return (
    <SummaryFrame>
      <p className="max-w-3xl text-base leading-relaxed">{summary.text}</p>
      <p className="mt-4 max-w-3xl text-xs leading-relaxed text-muted-foreground">
        Written by an AI model ({summary.model}) from the result above
        {summary.createdAt ? ` on ${day(summary.createdAt)}` : ""}. Every number and fund in it was
        checked against your result before it was shown. It explains your result; it doesn&apos;t
        change it, and it isn&apos;t financial advice.
      </p>
    </SummaryFrame>
  );
}

export function AiSummarySkeleton() {
  return (
    <SummaryFrame>
      <p className="text-sm text-muted-foreground" role="status">
        Writing a short summary of your result…
      </p>
      <div className="mt-3 h-4 w-full max-w-3xl animate-pulse bg-muted" />
      <div className="mt-2 h-4 w-2/3 max-w-2xl animate-pulse bg-muted" />
    </SummaryFrame>
  );
}

function SummaryFrame({ children }: { children: React.ReactNode }) {
  return (
    <section className="border-t border-foreground py-10" aria-labelledby="plain-words">
      <h2 id="plain-words" className="mb-4 text-2xl">
        In plain words <span className="text-base text-muted-foreground">(AI summary)</span>
      </h2>
      {children}
    </section>
  );
}
