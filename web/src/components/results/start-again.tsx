import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export function StartAgain({ label = "Start a new questionnaire" }: { label?: string }) {
  return (
    <Link href="/questionnaire" className={cn(buttonVariants({ variant: "outline" }), "h-11 px-6")}>
      {label}
    </Link>
  );
}
