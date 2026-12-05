import { headers } from "next/headers";
import Link from "next/link";
import { Suspense } from "react";
import { PageShell } from "@/components/results/page-shell";
import { StartAgain } from "@/components/results/start-again";
import { auth } from "@/lib/auth";
import { signInHref } from "@/lib/safe-next";

export default function NotFound() {
  return (
    <PageShell>
      <div className="py-16 sm:py-24">
        <p className="mb-3 text-xs tracking-[0.2em] text-muted-foreground uppercase">Not found</p>
        <h1 className="text-4xl sm:text-5xl">We couldn&apos;t find that result.</h1>
        <Suspense fallback={<p className="mt-4 max-w-xl text-muted-foreground">{MISTYPED}</p>}>
          <WhereToLook />
        </Suspense>
        <div className="mt-8">
          <StartAgain />
        </div>
      </div>
    </PageShell>
  );
}

const MISTYPED = "The link may be mistyped or incomplete.";
const link = "text-foreground underline underline-offset-4 hover:no-underline";

async function WhereToLook() {
  // If the sign-in check fails, fall back to the signed-out wording: it still gets them there.
  const session = await auth.api.getSession({ headers: await headers() }).catch(() => null);
  return (
    <p className="mt-4 max-w-xl text-muted-foreground">
      {MISTYPED}{" "}
      {session ? (
        <>
          Every result you&apos;ve had is listed under{" "}
          <Link href="/account" className={link}>
            My assessments
          </Link>
          .
        </>
      ) : (
        <>
          <Link href={signInHref("/account")} className={link}>
            Sign in
          </Link>{" "}
          to see every result you&apos;ve had, under My assessments on your account page.
        </>
      )}
    </p>
  );
}
