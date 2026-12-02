import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";
import { STEPS, emptyValues, type QuestionnaireValues } from "./schema";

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
      storage: createJSONStorage(() => localStorage),
      partialize: ({ values, step }): Draft => ({ values, step }),
      merge: (persisted, current) => {
        const saved = (persisted ?? {}) as Partial<Draft>;
        return {
          ...current,
          values: { ...emptyValues, ...saved.values },
          step: clampStep(saved.step),
        };
      },
    },
  ),
);
