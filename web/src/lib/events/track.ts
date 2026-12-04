import type { BrowserEvent } from "./schema";

/** Report a questionnaire step for /stats. Fire and forget: never awaited, never
 * shown to the customer, and a failure is ignored. */
export function track(event: BrowserEvent): void {
  try {
    fetch("/api/events", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(event),
      keepalive: true, // still sent if the page is navigating away
    }).catch(() => {});
  } catch {}
}
