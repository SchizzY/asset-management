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

type Draft = { values: QuestionnaireValues; step: number };

type DraftStore = Draft & {
  setValues: (values: QuestionnaireValues) => void;
  setStep: (step: number) => void;
  clear: () => void;
};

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
    (set) => ({
      values: emptyValues,
      step: 0,
      setValues: (values) => set({ values }),
      setStep: (step) => set({ step: clampStep(step) }),
      clear: () => {
        set({ values: emptyValues, step: 0 });
        useDraft.persist.clearStorage();
      },
    }),
    {
      name: DRAFT_STORAGE_KEY,
      version: 1,
      storage: createJSONStorage(() => safeLocalStorage),
      partialize: ({ values, step }): Draft => ({ values, step }),
      merge: (persisted, current) => {
        const saved = (persisted ?? {}) as Partial<Record<keyof Draft, unknown>>;
        const { values, dropped } = sanitizeValues(saved.values);
        return { ...current, values, step: dropped ? 0 : clampStep(saved.step) };
      },
    },
  ),
);
