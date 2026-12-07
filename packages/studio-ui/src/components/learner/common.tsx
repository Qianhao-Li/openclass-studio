"use client";

import { createContext, useContext, useMemo, useRef, useState } from "react";
import { useInterfaceLanguage } from "../../contexts/interface-language-context";
import { studyLabels } from "./labels";

import { learningApi } from "../../lib/learner-api";

export const StudySession = createContext<string | undefined>(undefined);
export function useLearning() {
  const session = useContext(StudySession);
  return useMemo(() => learningApi(session), [session]);
}

export function useStudyText() {
  const { language } = useInterfaceLanguage();
  return (key: keyof typeof studyLabels.en) => studyLabels[language][key];
}
export const button =
  "rounded-md border border-stone-300 bg-white px-3 py-1.5 text-sm font-medium text-stone-800 hover:bg-stone-100 focus-visible:ring-2 focus-visible:ring-stone-500 disabled:opacity-50";
export const primary =
  "rounded-md bg-stone-900 px-3 py-2 text-sm font-medium text-white hover:bg-stone-700 focus-visible:ring-2 focus-visible:ring-stone-500 disabled:opacity-50";
export const field =
  "w-full rounded-md border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900";
export const label = "grid gap-1 text-sm font-medium text-stone-700";

export function useCommand() {
  const busyRef = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const receipt = useRef({ fingerprint: "", id: "" });
  async function run(work: (id: string) => Promise<void>, fingerprint = "") {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError("");
    if (!receipt.current.id || receipt.current.fingerprint !== fingerprint) {
      receipt.current = { id: crypto.randomUUID(), fingerprint };
    }
    try {
      await work(receipt.current.id);
      receipt.current.id = "";
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }
  return { run, busy, error };
}

export function StudyStatus({ busy, error }: { busy: boolean; error: string }) {
  const t = useStudyText();
  return (
    <>
      {busy && (
        <p role="status" className="text-sm text-stone-600">
          {t("working")}
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-red-700">
          {error}
        </p>
      )}
    </>
  );
}
