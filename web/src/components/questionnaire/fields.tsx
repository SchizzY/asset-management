"use client";

import { CheckIcon } from "lucide-react";
import type { ReactNode } from "react";
import {
  Controller,
  useWatch,
  type FieldError,
  type UseFormReturn,
} from "react-hook-form";
import { cn } from "@/lib/utils";
import type { Option } from "@/lib/questionnaire/options";
import type { FieldName, QuestionnaireValues } from "@/lib/questionnaire/schema";

type Form = UseFormReturn<QuestionnaireValues>;

const errorId = (name: string) => `${name}-error`;
const descId = (name: string) => `${name}-desc`;

/** Numbered question row: number in the margin, question and answers to the right. */
export function Question({
  n,
  name,
  label,
  description,
  optional,
  error,
  as = "group",
  children,
}: {
  n?: number;
  name: FieldName;
  label: ReactNode;
  description?: ReactNode;
  optional?: boolean;
  error?: FieldError | { message?: string };
  /** "group": a set of options labelled by the heading. "input": a single control labelled via htmlFor. */
  as?: "group" | "input";
  children: ReactNode;
}) {
  const titleId = `${name}-title`;
  const describedBy =
    [description && descId(name), error && errorId(name)].filter(Boolean).join(" ") ||
    undefined;
  const titleClass = "font-heading text-xl leading-snug sm:text-2xl";
  const optionalTag = optional && (
    <span className="ml-2 align-middle font-sans text-xs tracking-wide text-muted-foreground uppercase">
      Optional
    </span>
  );
  return (
    <div
      {...(as === "group"
        ? { role: "group", "aria-labelledby": titleId, "aria-describedby": describedBy }
        : {})}
      className="grid scroll-mt-28 gap-x-8 gap-y-3 border-t border-border pt-8 pb-3 first:border-t-0 md:grid-cols-[3rem_1fr]"
      data-invalid={error ? true : undefined}
      data-field={name}
    >
      <span aria-hidden className="pt-1.5 font-mono text-xs text-muted-foreground tabular-nums">
        {n !== undefined ? String(n).padStart(2, "0") : "—"}
      </span>
      <div className="flex min-w-0 flex-col gap-4">
        <div className="flex flex-col gap-1">
          {as === "input" ? (
            <label id={titleId} htmlFor={name} className={titleClass}>
              {label}
              {optionalTag}
            </label>
          ) : (
            <h3 id={titleId} className={titleClass}>
              {label}
              {optionalTag}
            </h3>
          )}
          {description && (
            <p id={descId(name)} className="text-sm text-muted-foreground">
              {description}
            </p>
          )}
        </div>
        <div>{children}</div>
        {/* Fixed-height slot: errors appearing or clearing must not shift the layout.
            Otherwise blur-validation on mousedown moves the next option away before
            mouseup, and the customer's click is silently lost. */}
        <p
          id={errorId(name)}
          role={error?.message ? "alert" : undefined}
          className="-mt-1 min-h-5 text-sm leading-5 text-destructive"
        >
          {error?.message}
        </p>
      </div>
    </div>
  );
}

const tile =
  "group/tile flex cursor-pointer items-center gap-3 border border-border bg-background px-4 py-3.5 text-sm transition-colors hover:border-foreground/40 has-[:checked]:border-foreground has-[:checked]:bg-secondary has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ring";

const radioDot =
  "size-4 shrink-0 cursor-pointer appearance-none rounded-full border border-input bg-background transition-[border-width,border-color] checked:border-[5px] checked:border-foreground focus-visible:outline-none";

const gridCols = {
  1: "grid-cols-1",
  2: "grid-cols-1 sm:grid-cols-2",
  3: "grid-cols-1 sm:grid-cols-3",
  4: "grid-cols-2 sm:grid-cols-4",
} as const;

export function ChoiceField({
  form,
  n,
  name,
  label,
  description,
  options,
  columns = 2,
}: {
  form: Form;
  n?: number;
  name: FieldName;
  label: ReactNode;
  description?: ReactNode;
  options: readonly Option[];
  columns?: keyof typeof gridCols;
}) {
  const error = form.formState.errors[name] as FieldError | undefined;
  return (
    <Question n={n} name={name} label={label} description={description} error={error}>
      <div className={cn("grid gap-2", gridCols[columns])}>
        {options.map((o) => (
          <label key={o.value} className={tile}>
            <input
              type="radio"
              value={o.value}
              className={radioDot}
              {...form.register(name)}
            />
            <span>{o.label}</span>
          </label>
        ))}
      </div>
    </Question>
  );
}

export function MultiChoiceField({
  form,
  n,
  name,
  label,
  description,
  options,
  exclusiveValue,
  columns = 2,
}: {
  form: Form;
  n?: number;
  name: "exclusions";
  label: ReactNode;
  description?: ReactNode;
  options: readonly Option[];
  /** Selecting this value clears the others, and vice versa (e.g. "none"). */
  exclusiveValue?: string;
  columns?: keyof typeof gridCols;
}) {
  const error = form.formState.errors[name] as FieldError | undefined;
  return (
    <Question n={n} name={name} label={label} description={description} error={error}>
      <Controller
        control={form.control}
        name={name}
        render={({ field }) => {
          const selected = new Set<string>(field.value ?? []);
          const toggle = (v: string, on: boolean) => {
            let next: string[];
            if (on && v === exclusiveValue) next = [v];
            else if (on) next = [...selected].filter((x) => x !== exclusiveValue).concat(v);
            else next = [...selected].filter((x) => x !== v);
            field.onChange(next);
          };
          return (
            <div className={cn("grid gap-2", gridCols[columns])}>
              {options.map((o, i) => (
                <label key={o.value} className={tile}>
                  <span className="relative flex size-4 shrink-0">
                    <input
                      ref={i === 0 ? field.ref : undefined}
                      type="checkbox"
                      name={field.name}
                      value={o.value}
                      checked={selected.has(o.value)}
                      onChange={(e) => toggle(o.value, e.target.checked)}
                      onBlur={field.onBlur}
                      aria-invalid={error ? true : undefined}
                      className="peer size-4 cursor-pointer appearance-none rounded-[2px] border border-input bg-background checked:border-foreground checked:bg-foreground focus-visible:outline-none"
                    />
                    <CheckIcon
                      aria-hidden
                      className="pointer-events-none absolute inset-0 m-auto hidden size-3 text-background peer-checked:block"
                      strokeWidth={3}
                    />
                  </span>
                  <span>{o.label}</span>
                </label>
              ))}
            </div>
          );
        }}
      />
    </Question>
  );
}

const textInput =
  "h-12 w-full border border-input bg-background px-4 text-base tabular-nums transition-colors outline-none placeholder:text-muted-foreground/70 hover:border-foreground/40 focus-visible:border-foreground focus-visible:ring-0 aria-invalid:border-destructive";

export function TextField({
  form,
  n,
  name,
  label,
  description,
  placeholder,
  prefix,
  inputMode,
  autoComplete,
  maxLength,
  widthClass = "max-w-xs",
}: {
  form: Form;
  n?: number;
  name: "yearOfBirth" | "initialAmount" | "monthlyContribution";
  label: ReactNode;
  description?: ReactNode;
  placeholder?: string;
  prefix?: string;
  inputMode?: "numeric" | "decimal";
  autoComplete?: string;
  maxLength?: number;
  widthClass?: string;
}) {
  const error = form.formState.errors[name];
  return (
    <Question
      as="input"
      n={n}
      name={name}
      label={label}
      description={description}
      error={error}
    >
      <div className={cn("relative", widthClass)}>
        {prefix && (
          <span className="pointer-events-none absolute inset-y-0 left-4 flex items-center text-sm text-muted-foreground">
            {prefix}
          </span>
        )}
        <input
          id={name}
          type="text"
          inputMode={inputMode}
          autoComplete={autoComplete}
          placeholder={placeholder}
          maxLength={maxLength}
          aria-invalid={error ? true : undefined}
          aria-describedby={
            [description && descId(name), error && errorId(name)]
              .filter(Boolean)
              .join(" ") || undefined
          }
          className={cn(textInput, prefix && "pl-14")}
          {...form.register(name)}
        />
      </div>
    </Question>
  );
}

export function NotesField({ form, label, description }: { form: Form; label: ReactNode; description?: ReactNode }) {
  const error = form.formState.errors.notes;
  const len = useWatch({ control: form.control, name: "notes" })?.length ?? 0;
  return (
    <Question as="input" name="notes" label={label} description={description} optional error={error}>
      <textarea
        id="notes"
        rows={5}
        maxLength={1000}
        aria-invalid={error ? true : undefined}
        aria-describedby="notes-desc notes-count"
        className="w-full resize-y border border-input bg-background px-4 py-3 text-base leading-relaxed outline-none placeholder:text-muted-foreground/70 hover:border-foreground/40 focus-visible:border-foreground"
        placeholder="For example: a large expense coming up, other investments you hold, or anything that makes your situation unusual."
        {...form.register("notes")}
      />
      <p id="notes-count" className="mt-2 text-right font-mono text-xs text-muted-foreground tabular-nums">
        {len} / 1000
      </p>
    </Question>
  );
}
