"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, useSyncExternalStore } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { authClient } from "@/lib/auth-client";

type Mode = "sign-in" | "sign-up";

const COPY = {
  "sign-in": { title: "Sign in", button: "Sign in", busy: "Signing in…" },
  "sign-up": { title: "Create an account", button: "Create account", busy: "Creating…" },
} as const;

/** Better Auth's error codes, in plain words. Anything else gets a generic line. */
function message(code: string | undefined, mode: Mode, status?: number): string {
  if (status === 429) return "Too many tries. Please wait a minute and try again.";
  switch (code) {
    case "INVALID_EMAIL_OR_PASSWORD":
      return "That email and password don't match an account.";
    case "USER_ALREADY_EXISTS":
    case "USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL":
      return "There's already an account with this email. Sign in instead.";
    case "PASSWORD_TOO_SHORT":
      return "Use at least 8 characters for your password.";
    case "PASSWORD_TOO_LONG":
      return "Use at most 128 characters for your password.";
    case "INVALID_EMAIL":
      return "Enter a valid email address.";
    default:
      return mode === "sign-in"
        ? "We couldn't sign you in just now. Please try again."
        : "We couldn't create your account just now. Please try again.";
  }
}

const noop = () => () => {};

/** False in the server HTML, true once React runs in the browser. */
const useHydrated = () => useSyncExternalStore(noop, () => true, () => false);

export function AuthForm({ mode, next }: { mode: Mode; next: string }) {
  const router = useRouter();
  const hydrated = useHydrated();
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const copy = COPY[mode];

  const onSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const email = String(data.get("email") ?? "").trim();
    const password = String(data.get("password") ?? "");
    setPending(true);
    setError(null);
    try {
      // No display name is asked for: we never need one, so we don't keep one.
      const { error } =
        mode === "sign-in"
          ? await authClient.signIn.email({ email, password })
          : await authClient.signUp.email({ email, password, name: "" });
      if (error) {
        setError(message(error.code, mode, error.status));
        return;
      }
      router.replace(next);
      router.refresh();
    } catch {
      setError(message(undefined, mode));
    } finally {
      setPending(false);
    }
  };

  const other = mode === "sign-in" ? "/sign-up" : "/sign-in";
  const otherHref = `${other}${next === "/" ? "" : `?next=${encodeURIComponent(next)}`}`;

  return (
    // method="post" and a disabled button until hydrated: a submit before the page's
    // script runs must never put the password in the URL as a GET query.
    <form method="post" onSubmit={onSubmit} className="max-w-md py-12 sm:py-16">
      <h1 className="text-4xl sm:text-5xl">{copy.title}</h1>
      <p className="mt-3 text-muted-foreground">
        {mode === "sign-in"
          ? "Sign in to submit your answers and see your results. Only you can open them."
          : "An account keeps your results private: only you can open them."}
      </p>
      <div className="mt-8 grid gap-2">
        <Label htmlFor="email">Email</Label>
        <Input id="email" name="email" type="email" autoComplete="email" required className="h-11" />
      </div>
      <div className="mt-5 grid gap-2">
        <Label htmlFor="password">Password</Label>
        <Input
          id="password"
          name="password"
          type="password"
          autoComplete={mode === "sign-in" ? "current-password" : "new-password"}
          minLength={8}
          maxLength={128}
          required
          aria-describedby="password-hint"
          className="h-11"
        />
        <p id="password-hint" className="text-xs text-muted-foreground">
          {mode === "sign-in"
            ? "There's no password reset yet, so keep your password somewhere safe."
            : "At least 8 characters. There's no password reset yet, so keep it somewhere safe."}
        </p>
      </div>
      <p role="alert" aria-live="polite" className="mt-4 min-h-5 text-sm text-destructive">
        {error}
      </p>
      <Button type="submit" className="mt-2 h-11 px-6" disabled={pending || !hydrated}>
        {pending ? copy.busy : copy.button}
      </Button>
      <p className="mt-8 text-sm text-muted-foreground">
        {mode === "sign-in" ? "New here? " : "Already have an account? "}
        <Link href={otherHref} className="text-foreground underline underline-offset-4 hover:no-underline">
          {mode === "sign-in" ? "Create an account" : "Sign in"}
        </Link>
      </p>
    </form>
  );
}

