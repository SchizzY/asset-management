import type { Metadata } from "next";
import { headers } from "next/headers";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { AdminView } from "@/components/admin/admin-view";
import { PageShell } from "@/components/results/page-shell";
import { StatsNumbers, StatsSkeleton } from "@/components/stats/stats-gate";
import { currentAdmin } from "@/lib/admin/role";
import { getApiStatus, webSettings } from "@/lib/admin/status";

export const metadata: Metadata = {
  title: "Admin · Asset Management",
  robots: { index: false, follow: false },
};

// Admins only. src/proxy.ts answers 404 to everyone else before this renders;
// the check below runs again, in case the proxy is ever bypassed.
export default function AdminPage(props: PageProps<"/admin">) {
  return (
    <PageShell>
      <Suspense fallback={<StatsSkeleton />}>
        <AdminGate searchParams={props.searchParams} />
      </Suspense>
    </PageShell>
  );
}

async function AdminGate({ searchParams }: { searchParams: PageProps<"/admin">["searchParams"] }) {
  const adminId = await currentAdmin(await headers());
  if (!adminId) notFound();
  return (
    <>
      <section className="pt-12 pb-6 sm:pt-16">
        <p className="mb-4 text-xs tracking-[0.2em] text-muted-foreground uppercase">For admins</p>
        <h1 className="text-4xl sm:text-5xl">Admin</h1>
        <p className="mt-4 max-w-2xl text-muted-foreground">
          How each part of Asset Management is doing, how it is set up, and how it is being used. Secret
          settings show only whether they are set; nothing here is about any one customer.
        </p>
      </section>
      <AdminView api={await getApiStatus(adminId)} web={webSettings()} />
      <section aria-labelledby="usage" className="mt-16 border-t border-foreground pt-8">
        <h2 id="usage" className="text-3xl sm:text-4xl">
          Usage
        </h2>
        <p className="mt-2 mb-6 max-w-2xl text-sm text-muted-foreground">
          The same counts as the /stats page.
        </p>
        <Suspense fallback={<StatsSkeleton />}>
          <StatsNumbers searchParams={searchParams} access={{ adminId }} basePath="/admin" />
        </Suspense>
      </section>
    </>
  );
}
