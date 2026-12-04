import type { Metadata } from "next";
import { Suspense } from "react";
import { PageShell } from "@/components/results/page-shell";
import { Result } from "@/components/results/result";
import { ResultSkeleton } from "@/components/results/skeleton";

export const metadata: Metadata = {
  title: "Your result · Asset Management",
};

export default function AssessmentPage(props: PageProps<"/assessments/[id]">) {
  return (
    <PageShell>
      <Suspense fallback={<ResultSkeleton />}>
        <Result params={props.params} />
      </Suspense>
    </PageShell>
  );
}
