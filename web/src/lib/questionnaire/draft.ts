import { create } from "zustand";
import { createJSONStorage, persist, type StateStorage } from "zustand/middleware";
import {
  STEPS,
  emptyValues,
  questionnaireSchema,
  type FieldName,
  type QuestionnaireValues,
} from "./schema";

export const DRAFT_STORAGE_KEY = "asset-management.questionnaire";
export const REVIEW = STEPS.length;

// visitId: a random id for this run through the questionnaire, so /stats can count
// its funnel per visit. It identifies nothing but the visit and goes with the draft.
type Draft = { values: QuestionnaireValues; step: number; visitId: string | null };

type DraftStore = Draft & {
  setValues: (values: QuestionnaireValues) => void;
  setStep: (step: number) => void;
  /** The current visit's id, creating one if needed; `isNew` the first time. */
  startVisit: () => { visitId: string; isNew: boolean };
  clear: () => void;
};

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** A v4 uuid. crypto.randomUUID only exists on https and localhost, so build it by hand. */
function newVisitId(): string {
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const hex = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

const clampStep = (step: unknown) => Math.min(Math.max(Number(step) || 0, 0), REVIEW);

export const hasAnswers = (values: Partial<QuestionnaireValues>) =>
  Object.values(values).some((v) =>
    Array.isArray(v) ? v.length > 0 : v !== undefined && v !== null && v !== "",
  );

const safeLocalStorage: StateStorage = {
  getItem: (name) => {
    try {
      return localStorage.getItem(name);
    } catch {
      return null;
    }
  },
  setItem: (name, value) => {
    try {
      localStorage.setItem(name, value);
    } catch {}
  },
  removeItem: (name) => {
    try {
      localStorage.removeItem(name);
    } catch {}
  },
};

const exclusionOption = questionnaireSchema.shape.exclusions.element;

function sanitizeValues(saved: unknown): { values: QuestionnaireValues; dropped: boolean } {
  const values: Record<string, unknown> = { ...emptyValues };
  if (!saved || typeof saved !== "object") return { values: emptyValues, dropped: false };
  let dropped = false;
  for (const [key, value] of Object.entries(saved)) {
    if (!(key in emptyValues)) continue;
    const name = key as FieldName;
    const empty = emptyValues[name];
    const ok =
      typeof empty === "string"
        ? typeof value === "string"
        : Array.isArray(empty)
          ? Array.isArray(value) && value.every((v) => exclusionOption.safeParse(v).success)
          : value === undefined || questionnaireSchema.shape[name].safeParse(value).success;
    if (ok) values[name] = value;
    else dropped = true;
  }
  return { values: values as QuestionnaireValues, dropped };
}

export const useDraft = create<DraftStore>()(
  persist(
    (set, get) => ({
      values: emptyValues,
      step: 0,
      visitId: null,
      setValues: (values) => set({ values }),
      setStep: (step) => set({ step: clampStep(step) }),
      startVisit: () => {
        const current = get().visitId;
        if (current) return { visitId: current, isNew: false };
        const visitId = newVisitId();
        set({ visitId });
        return { visitId, isNew: true };
      },
      clear: () => {
        set({ values: emptyValues, step: 0, visitId: null });
        useDraft.persist.clearStorage();
      },
    }),
    {
      name: DRAFT_STORAGE_KEY,
      version: 1,
      storage: createJSONStorage(() => safeLocalStorage),
      partialize: ({ values, step, visitId }): Draft => ({ values, step, visitId }),
      merge: (persisted, current) => {
        const saved = (persisted ?? {}) as Partial<Record<keyof Draft, unknown>>;
        const { values, dropped } = sanitizeValues(saved.values);
        const visitId =
          typeof saved.visitId === "string" && UUID.test(saved.visitId) ? saved.visitId : null;
        return { ...current, values, step: dropped ? 0 : clampStep(saved.step), visitId };
      },
    },
  ),
);
