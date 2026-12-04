import { SiteFooter, SiteHeader } from "@/components/site-header";

/** Header, side padding and footer shared by the result page and its not-found/error states. */
export function PageShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col px-6 sm:px-10">
      <SiteHeader />
      <main className="flex-1">{children}</main>
      <SiteFooter />
    </div>
  );
}
