import type { Metadata } from "next";
import { Suspense } from "react";
import { AuthPage } from "@/components/auth/auth-page";
import { PageShell } from "@/components/results/page-shell";

export const metadata: Metadata = { title: "Sign in · Asset Management" };

export default function Page(props: PageProps<"/sign-in">) {
  return (
    <PageShell>
      <Suspense fallback={<div className="min-h-[50vh]" />}>
        <AuthPage mode="sign-in" searchParams={props.searchParams} />
      </Suspense>
    </PageShell>
  );
}
