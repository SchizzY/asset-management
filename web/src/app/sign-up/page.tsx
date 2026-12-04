import type { Metadata } from "next";
import { Suspense } from "react";
import { AuthPage } from "@/components/auth/auth-page";
import { PageShell } from "@/components/results/page-shell";

export const metadata: Metadata = { title: "Create an account · Asset Management" };

export default function Page(props: PageProps<"/sign-up">) {
  return (
    <PageShell>
      <Suspense fallback={<div className="min-h-[50vh]" />}>
        <AuthPage mode="sign-up" searchParams={props.searchParams} />
      </Suspense>
    </PageShell>
  );
}
