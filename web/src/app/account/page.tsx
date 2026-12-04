import type { Metadata } from "next";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { DeleteAccount } from "@/components/auth/delete-account";
import { PageShell } from "@/components/results/page-shell";
import { auth } from "@/lib/auth";
import { signInHref } from "@/lib/safe-next";

export const metadata: Metadata = { title: "Your account · Asset Management" };

export default function AccountPage() {
  return (
    <PageShell>
      <Suspense fallback={<div className="min-h-[50vh]" />}>
        <Account />
      </Suspense>
    </PageShell>
  );
}

async function Account() {
  const session = await auth.api.getSession({ headers: await headers() });
  if (!session) redirect(signInHref("/account"));
  return (
    <div className="max-w-2xl py-12 sm:py-16">
      <p className="mb-3 text-xs tracking-[0.2em] text-muted-foreground uppercase">Your account</p>
      <h1 className="text-4xl sm:text-5xl">{session.user.email}</h1>
      <section aria-labelledby="delete" className="mt-12 border-t border-foreground pt-8">
        <h2 id="delete" className="text-2xl">Delete my account</h2>
        <div className="mt-3 space-y-3 text-sm leading-relaxed text-muted-foreground">
          <p>
            This deletes your sign-in and makes every answer you gave unreadable, to us and to
            anyone else, for good. You won&apos;t be able to open your results again.
          </p>
          <p>
            Your results are permanent records, so they aren&apos;t removed: what stays is
            anonymous (a risk profile, its scores and a list of funds), with nothing left that
            links it to you. Copies in our backups expire within 30 days, after which the
            deletion is complete everywhere.
          </p>
        </div>
        <DeleteAccount />
      </section>
    </div>
  );
}
