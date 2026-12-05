"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowLeftIcon, ArrowRightIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useForm, type UseFormReturn } from "react-hook-form";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { authClient } from "@/lib/auth-client";
import { track } from "@/lib/events/track";
import { REVIEW, hasAnswers, useDraft } from "@/lib/questionnaire/draft";
import {
  STEPS,
  emptyValues,
  questionnaireSchema,
  toSubmission,
  type FieldName,
  type QuestionnaireValues,
} from "@/lib/questionnaire/schema";
import { signInHref } from "@/lib/safe-next";
import { Progress } from "./progress";
import { Review } from "./review";
import { SECTIONS, StepIntro } from "./sections";

const STEP_CHANGE_GUARD_MS = 500;

type Submission = ReturnType<typeof toSubmission>;

/** This visit's id for /stats; the first call of a visit counts it as started
 * (a reload restores the draft and is the same visit). */
function currentVisit(): string {
  const { visitId, isNew } = useDraft.getState().startVisit();
  if (isNew) track({ type: "questionnaire_started", visitId });
  return visitId;
}

function useDraftAutosave(form: UseFormReturn<QuestionnaireValues>, enabled: boolean) {
  useEffect(() => {
    if (!enabled) return;
    return form.subscribe({
      formState: { values: true },
      callback: ({ values }) => {
        useDraft.getState().setValues(values);
        if (hasAnswers(values)) currentVisit(); // after Start over, the next answer starts a visit
      },
    });
  }, [form, enabled]);
}

export function Questionnaire() {
  const [savedValues] = useState(() => useDraft.getState().values);
  const form = useForm<QuestionnaireValues>({
    resolver: zodResolver(questionnaireSchema),
    defaultValues: savedValues,
    mode: "onTouched",
  });
  const step = useDraft((s) => s.step);
  const setStep = useDraft((s) => s.setStep);
  const clearDraft = useDraft((s) => s.clear);
  const [restored, setRestored] = useState(() => hasAnswers(savedValues));
  const [submitted, setSubmitted] = useState<Submission | null>(null);
  const router = useRouter();
  // Anyone can fill in the questionnaire; submitting needs an account. The draft is
  // kept on this device while they sign in, and the review step is where they return.
  const { data: session, isPending: sessionPending } = authClient.useSession();
  const signedOut = !sessionPending && !session;
  const toSignIn = () => router.push(signInHref("/questionnaire"));
  const topRef = useRef<HTMLDivElement>(null);
  const stepChangedAt = useRef(-Infinity);
  const inFlight = useRef(false);

  useDraftAutosave(form, !submitted);
  useEffect(() => void currentVisit(), []);

  const scrollToTop = () =>
    requestAnimationFrame(() => topRef.current?.scrollIntoView({ behavior: "smooth" }));

  const goTo = (s: number) => {
    if (s > step) stepChangedAt.current = performance.now();
    setStep(s);
    scrollToTop();
  };

  const focusFirstError = (fields: readonly FieldName[]) => {
    const first = fields.find((f) => form.formState.errors[f]);
    if (!first) return;
    document
      .querySelector(`[data-field="${first}"]`)
      ?.scrollIntoView({ behavior: "smooth", block: "start" });
    form.setFocus(first, { shouldSelect: true });
  };

  const next = async () => {
    const fields = STEPS[step].fields;
    if (!(await form.trigger(fields))) return focusFirstError(fields);
    const visitId = currentVisit();
    track({ type: "step_completed", visitId, part: STEPS[step].id });
    if (step + 1 === REVIEW) track({ type: "review_opened", visitId });
    goTo(step + 1);
  };

  const startOver = () => {
    form.reset(emptyValues);
    setRestored(false);
    setSubmitted(null);
    goTo(0);
    clearDraft();
  };

  const send = async (values: QuestionnaireValues) => {
    const payload = toSubmission(values);
    const visitId = currentVisit();
    let res: Response;
    try {
      res = await fetch("/api/assessments", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Visit-Id": visitId },
        body: JSON.stringify(payload),
      });
    } catch {
      toast.error("We couldn't reach the server. Check your connection and try again.");
      return;
    }
    if (res.status === 401) {
      toast.error("Please sign in again to submit. Your answers are saved.");
      toSignIn();
      return;
    }
    if (res.status === 422) {
      toast.error("Some answers weren't accepted. Please check them and try again.");
      return;
    }
    if (res.status === 429) {
      toast.error("Too many tries. Please wait a minute and try again.");
      return;
    }
    if (!res.ok) {
      toast.error("Something went wrong on our side. Your answers are saved — please try again.");
      return;
    }
    let id: string | undefined;
    try {
      id = (await res.json()).id;
    } catch {}
    setSubmitted(payload);
    clearDraft();
    // Opening the result says the answers went in; a toast would only sit over it.
    if (id) router.push(`/assessments/${id}`);
    else toast.success("Answers submitted");
    scrollToTop();
  };

  const sendOnce = async (values: QuestionnaireValues) => {
    if (inFlight.current) return;
    inFlight.current = true;
    try {
      await send(values);
    } finally {
      inFlight.current = false;
    }
  };

  const showFirstInvalidStep = (errors: Partial<Record<FieldName, unknown>>) => {
    const firstStep = STEPS.findIndex((s) => s.fields.some((f) => errors[f]));
    if (firstStep < 0) return;
    goTo(firstStep);
    setTimeout(() => focusFirstError(STEPS[firstStep].fields), 300);
  };

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (performance.now() - stepChangedAt.current < STEP_CHANGE_GUARD_MS) return;
    if (step !== REVIEW) next();
    else if (signedOut) toSignIn();
    else form.handleSubmit(sendOnce, showFirstInvalidStep)();
  };

  const errorCount =
    step < REVIEW ? STEPS[step].fields.filter((f) => form.formState.errors[f]).length : 0;
  const Section = step < REVIEW ? SECTIONS[step] : null;

  return (
    <div ref={topRef} className="scroll-mt-0">
      <Progress
        step={submitted ? REVIEW : step}
        onJump={submitted ? undefined : (s) => s < step && goTo(s)}
      />

      {submitted ? (
        <Submitted onStartOver={startOver} />
      ) : (
        <form noValidate onSubmit={onSubmit}>
          {restored && step < REVIEW && (
            <div className="mt-8 flex flex-wrap items-center justify-between gap-3 border border-border bg-secondary px-4 py-3 text-sm">
              <span>We&apos;ve restored the answers you saved on this device.</span>
              <button
                type="button"
                onClick={startOver}
                className="text-sm underline underline-offset-4 hover:no-underline"
              >
                Start over
              </button>
            </div>
          )}

          {Section ? (
            <StepIntro step={step} />
          ) : (
            <div className="pt-12 pb-4">
              <h1 className="text-4xl sm:text-5xl">Check your answers</h1>
              <p className="mt-3 max-w-xl text-muted-foreground">
                Once you submit, your answers and the assessment based on them are
                saved as a permanent record and can&apos;t be changed. You can always
                start a new assessment.
              </p>
              {signedOut && (
                <p className="mt-3 max-w-xl text-muted-foreground">
                  You&apos;ll need an account to see your result, so only you can open it. Your
                  answers stay saved on this device while you sign in.
                </p>
              )}
            </div>
          )}

          <div className="pb-6">
            {Section ? <Section form={form} /> : <Review values={form.getValues()} onEdit={goTo} />}
          </div>

          <div className="sticky bottom-0 -mx-6 bg-background/95 px-6 backdrop-blur sm:-mx-10 sm:px-10">
            <div className="flex items-center justify-between gap-4 border-t border-foreground py-4">
              {step > 0 ? (
                <Button type="button" variant="ghost" className="h-11 px-4" onClick={() => goTo(step - 1)}>
                  <ArrowLeftIcon /> Back
                </Button>
              ) : (
                <span />
              )}
              <div className="flex items-center gap-4">
                {errorCount > 0 && (
                  <span role="status" className="hidden text-sm text-destructive sm:inline">
                    {errorCount === 1 ? "1 question needs" : `${errorCount} questions need`} an
                    answer
                  </span>
                )}
                <Button type="submit" className="h-11 px-6" disabled={form.formState.isSubmitting}>
                  {step === REVIEW ? (
                    form.formState.isSubmitting ? (
                      "Submitting…"
                    ) : signedOut ? (
                      "Sign in to see your result"
                    ) : (
                      "Submit answers"
                    )
                  ) : (
                    <>
                      {step === REVIEW - 1 ? "Review answers" : "Continue"} <ArrowRightIcon />
                    </>
                  )}
                </Button>
              </div>
            </div>
          </div>
        </form>
      )}
    </div>
  );
}

function Submitted({ onStartOver }: { onStartOver: () => void }) {
  return (
    <div className="py-16" aria-live="polite">
      <p className="mb-3 text-xs tracking-[0.2em] text-muted-foreground uppercase">Submitted</p>
      <h1 className="text-4xl sm:text-5xl">Thank you — your answers are in.</h1>
      <p className="mt-4 max-w-xl text-muted-foreground">Taking you to your result…</p>
      <Button type="button" variant="outline" className="mt-8 h-11 px-6" onClick={onStartOver}>
        Start a new questionnaire
      </Button>
    </div>
  );
}
