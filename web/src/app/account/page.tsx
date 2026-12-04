import type { Metadata } from "next";
import { headers } from "next/headers";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { DeleteAccount } from "@/components/auth/delete-account";
import { PageShell } from "@/components/results/page-shell";
import { StartAgain } from "@/components/results/start-again";
import { isAdmin } from "@/lib/admin/role";
import { auth } from "@/lib/auth";
import { ResultUnavailable, listAssessments } from "@/lib/results/api";
import { PROFILE_LABEL, day } from "@/lib/results/copy";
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
  const admin = await isAdmin(session.user.id).catch(() => false);
  return (
    <div className="max-w-2xl py-12 sm:py-16">
      <p className="mb-3 text-xs tracking-[0.2em] text-muted-foreground uppercase">Your account</p>
      <h1 className="text-4xl sm:text-5xl">{session.user.email}</h1>
      {admin && (
        <p className="mt-4 text-sm">
          You are an admin.{" "}
          <Link href="/admin" className="underline underline-offset-4 hover:no-underline">
            Open the admin page
          </Link>
        </p>
      )}
      <section aria-labelledby="my-assessments" className="mt-12 border-t border-foreground pt-8">
        <h2 id="my-assessments" className="text-2xl">My assessments</h2>
        <Suspense fallback={<p className="mt-3 text-sm text-muted-foreground">Loading your results…</p>}>
          <MyAssessments />
        </Suspense>
      </section>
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

async function MyAssessments() {
  let list;
  try {
    list = await listAssessments();
  } catch (e) {
    if (!(e instanceof ResultUnavailable)) throw e;
    return <Note>We couldn&apos;t load your results just now. Please try again in a moment.</Note>;
  }
  if (list.kind === "signed_out") redirect(signInHref("/account"));
  if (list.kind === "rate_limited") {
    return <Note>Results were opened too many times in a short while. Please wait a minute.</Note>;
  }
  if (list.items.length === 0) {
    return (
      <>
        <Note>You haven&apos;t completed a questionnaire yet.</Note>
        <div className="mt-6">
          <StartAgain label="Start the questionnaire" />
        </div>
      </>
    );
  }
  return (
    <ul className="mt-4 divide-y divide-border border-y border-border">
      {list.items.map((a) => (
        <li key={a.id}>
          <Link
            href={`/assessments/${a.id}`}
            className="flex items-baseline justify-between gap-4 px-4 py-4 text-sm hover:bg-muted/50 focus-visible:bg-muted/50"
          >
            <span className="text-muted-foreground tabular-nums">{day(a.createdAt)}</span>{" "}
            <span>{PROFILE_LABEL[a.profile] ?? a.profile}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function Note({ children }: { children: React.ReactNode }) {
  return <p className="mt-3 text-sm leading-relaxed text-muted-foreground">{children}</p>;
}
