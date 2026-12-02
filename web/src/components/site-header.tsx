import Link from "next/link";

/** `rule={false}` when the page draws its own rule under the header (e.g. a progress bar). */
export function SiteHeader({ rule = true }: { rule?: boolean }) {
  return (
    <header
      className={`flex items-baseline justify-between py-5 ${rule ? "border-b border-foreground" : ""}`}
    >
      <Link href="/" className="text-sm font-medium tracking-[0.25em] uppercase">
        Asset Management
      </Link>
      <span className="text-xs tracking-wide text-muted-foreground uppercase">
        Demonstration only
      </span>
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="border-t border-border py-8 text-xs leading-relaxed text-muted-foreground">
      <p className="max-w-2xl">
        <span className="font-medium text-foreground">
          This is a technical exercise, not financial advice.
        </span>{" "}
        Nothing here is a recommendation to buy or sell any investment.
        Historical figures describe the past and do not predict future returns.
        The value of investments can fall as well as rise.
      </p>
    </footer>
  );
}
