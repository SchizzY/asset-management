"use client";

import { useActionState } from "react";
import { unlock, type UnlockState } from "@/app/stats/actions";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export function UnlockForm() {
  const [state, action, pending] = useActionState<UnlockState, FormData>(unlock, { error: null });
  return (
    <form action={action} className="max-w-md pb-16">
      <h2 className="text-2xl">Enter the stats token</h2>
      <p className="mt-2 text-sm text-muted-foreground">
        This page is for the team. The token is the STATS_TOKEN value the service was set up
        with. You&apos;ll stay signed in on this browser for 8 hours.
      </p>
      <div className="mt-6 grid gap-2">
        <Label htmlFor="stats-token">Stats token</Label>
        <Input
          id="stats-token"
          name="token"
          type="password"
          autoComplete="off"
          required
          aria-invalid={state.error ? true : undefined}
          aria-describedby="stats-token-error"
          className="h-11"
        />
        <p id="stats-token-error" aria-live="polite" className="min-h-5 text-sm text-destructive">
          {state.error}
        </p>
      </div>
      <Button type="submit" className="mt-2 h-11 px-6" disabled={pending}>
        {pending ? "Checking…" : "Show the numbers"}
      </Button>
    </form>
  );
}
