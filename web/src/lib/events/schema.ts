import { z } from "zod";

// The only events the browser may report; the API checks the same list (EventIn in
// api/app/schemas). Codes only: never answers, notes or anything about the person.
const visitId = z.uuid();

export const browserEvent = z.discriminatedUnion("type", [
  z.strictObject({ type: z.literal("questionnaire_started"), visitId }),
  z.strictObject({ type: z.literal("step_completed"), visitId, part: z.enum(["A", "B", "C"]) }),
  z.strictObject({ type: z.literal("review_opened"), visitId }),
]);

export type BrowserEvent = z.infer<typeof browserEvent>;

/** The event in a request body, or null if it's not JSON or not on the list. */
export function parseEvent(body: string): BrowserEvent | null {
  let json: unknown;
  try {
    json = JSON.parse(body);
  } catch {
    return null;
  }
  const parsed = browserEvent.safeParse(json);
  return parsed.success ? parsed.data : null;
}
