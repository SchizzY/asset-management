import type { Metadata } from "next";
import { Questionnaire } from "@/components/questionnaire/client-questionnaire";
import { SiteFooter, SiteHeader } from "@/components/site-header";

export const metadata: Metadata = {
  title: "Questionnaire · Asset Management",
};

export default function QuestionnairePage() {
  return (
    <div className="mx-auto flex w-full max-w-4xl flex-1 flex-col px-6 sm:px-10">
      <SiteHeader rule={false} />
      <main className="flex-1">
        <Questionnaire />
      </main>
      <SiteFooter />
    </div>
  );
}
