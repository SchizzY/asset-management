"use client";

import dynamic from "next/dynamic";

export const Questionnaire = dynamic(
  () => import("./questionnaire").then((m) => m.Questionnaire),
  { ssr: false, loading: () => <div className="min-h-[70vh]" /> },
);
