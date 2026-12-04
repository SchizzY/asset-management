import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { currentUserId } from "@/lib/auth";
import { safeNext } from "@/lib/safe-next";
import { AuthForm } from "./auth-form";

/** The sign-in or sign-up form; someone already signed in goes straight on. */
export async function AuthPage({
  mode,
  searchParams,
}: {
  mode: "sign-in" | "sign-up";
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const next = safeNext((await searchParams).next);
  if (await currentUserId(await headers())) redirect(next);
  return <AuthForm mode={mode} next={next} />;
}
