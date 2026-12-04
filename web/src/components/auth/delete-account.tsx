"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { authClient } from "@/lib/auth-client";

/** "Delete my account", confirmed with the password. */
export function DeleteAccount() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  const onSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const password = String(new FormData(e.currentTarget).get("password") ?? "");
    setPending(true);
    setError(null);
    try {
      const { error } = await authClient.deleteUser({ password });
      if (error) {
        setError(
          error.code === "INVALID_PASSWORD"
            ? "That password isn't right."
            : error.status === 429
              ? "Too many tries. Please wait a minute and try again."
              : "We couldn't delete your account just now. Please try again.",
        );
        return;
      }
      router.replace("/");
      router.refresh();
    } catch {
      setError("We couldn't delete your account just now. Please try again.");
    } finally {
      setPending(false);
    }
  };

  return (
    <form method="post" onSubmit={onSubmit} className="mt-6 max-w-md">
      <div className="grid gap-2">
        <Label htmlFor="delete-password">Your password, to confirm</Label>
        <Input
          id="delete-password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
          className="h-11"
        />
      </div>
      <p role="alert" aria-live="polite" className="mt-3 min-h-5 text-sm text-destructive">
        {error}
      </p>
      <Button type="submit" variant="destructive" className="mt-2 h-11 px-6" disabled={pending}>
        {pending ? "Deleting…" : "Delete my account"}
      </Button>
    </form>
  );
}
