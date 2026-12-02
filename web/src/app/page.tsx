import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";
import { SiteFooter, SiteHeader } from "@/components/site-header";
import { cn } from "@/lib/utils";

const steps = [
  {
    n: "01",
    title: "Your circumstances",
    body: "Your time horizon, savings cushion and income. This tells us how much risk you can afford to take.",
  },
  {
    n: "02",
    title: "How you feel about risk",
    body: "How you'd react when markets fall. This tells us how much risk you're comfortable living with.",
  },
  {
    n: "03",
    title: "A portfolio, explained",
    body: "A suggested mix of funds, with the reasons behind every part of it in plain language.",
  },
];

const facts = [
  { value: "5", unit: "min", label: "to complete" },
  { value: "15", unit: "", label: "questions in three short parts" },
  { value: "0", unit: "", label: "commitments — review everything first" },
];

export default function Home() {
  return (
    <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col px-6 sm:px-10">
      <SiteHeader />

      <main className="flex flex-1 flex-col">
        <section className="grid gap-10 py-16 sm:py-24 md:grid-cols-12">
          <div className="md:col-span-8">
            <p className="mb-6 text-xs tracking-[0.2em] text-muted-foreground uppercase">
              Risk profile &amp; portfolio
            </p>
            <h1 className="text-5xl leading-[1.05] sm:text-7xl">
              An investment plan that follows from{" "}
              <em className="italic">your</em> answers.
            </h1>
          </div>
          <div className="flex flex-col justify-end gap-6 md:col-span-4">
            <p className="text-base leading-relaxed text-muted-foreground">
              A short questionnaire about your circumstances and your appetite
              for risk. At the end you&apos;ll see the profile we assessed, the
              mix we&apos;d suggest, and exactly why.
            </p>
            <div className="flex items-center gap-4">
              <Link
                href="/questionnaire"
                className={cn(buttonVariants({ size: "lg" }), "h-11 px-6")}
              >
                Begin
              </Link>
              <span className="text-xs text-muted-foreground">
                Saves as you go
              </span>
            </div>
          </div>
        </section>

        <section
          aria-label="At a glance"
          className="grid border-y border-border sm:grid-cols-3"
        >
          {facts.map((f, i) => (
            <div
              key={f.label}
              className={`flex flex-col items-center justify-center gap-1 px-6 py-8 text-center ${
                i > 0 ? "border-t border-border sm:border-t-0 sm:border-l" : ""
              }`}
            >
              <span className="font-heading text-4xl tabular-nums">
                {f.value}
                {f.unit && (
                  <span className="ml-1 text-lg text-muted-foreground">{f.unit}</span>
                )}
              </span>
              <span className="max-w-[16rem] text-sm text-muted-foreground">{f.label}</span>
            </div>
          ))}
        </section>

        <section aria-labelledby="how" className="py-16 sm:py-20">
          <h2 id="how" className="mb-10 text-3xl">
            How it works
          </h2>
          <ol className="grid gap-10 sm:grid-cols-3 sm:gap-8">
            {steps.map((s) => (
              <li key={s.n} className="border-t border-foreground pt-5">
                <span className="font-mono text-xs text-muted-foreground">
                  {s.n}
                </span>
                <h3 className="mt-3 mb-2 text-xl">{s.title}</h3>
                <p className="text-sm leading-relaxed text-muted-foreground">
                  {s.body}
                </p>
              </li>
            ))}
          </ol>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}
