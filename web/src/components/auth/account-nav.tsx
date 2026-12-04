"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { authClient } from "@/lib/auth-client";
import { signInHref } from "@/lib/safe-next";

const link = "text-xs tracking-wide uppercase underline-offset-4 hover:underline";

/** "Sign in", or the signed-in email with "Sign out", in the site header. */
export function AccountNav() {
  const { data, isPending } = authClient.useSession();
  const pathname = usePathname();
  const router = useRouter();

  if (isPending) return <span className="w-14" aria-hidden />;
  if (!data) {
    const onAuthPage = pathname === "/sign-in" || pathname === "/sign-up";
    return onAuthPage ? null : (
      <Link href={signInHref(pathname)} className={link}>
        Sign in
      </Link>
    );
  }

  const signOut = async () => {
    await authClient.signOut();
    router.push("/");
    router.refresh();
  };

  return (
    <span className="flex items-baseline gap-4">
      <Link href="/account" className={`${link} hidden text-muted-foreground normal-case sm:inline`}>
        {data.user.email}
      </Link>
      <button type="button" onClick={signOut} className={link}>
        Sign out
      </button>
    </span>
  );
}
