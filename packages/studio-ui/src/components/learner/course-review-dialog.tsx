"use client";

import { useEffect, useRef } from "react";
import { useSearchParams } from "next/navigation";
import { X } from "lucide-react";
import type { AIModelSelection } from "../../types";
import { StudyDesk } from "./desk";
import { StudySession, useStudyText } from "./common";

export function CourseReviewDialog({
  lesson,
  model,
  session,
}: {
  lesson: string;
  model?: AIModelSelection | null;
  session?: string;
}) {
  const t = useStudyText();
  const dialog = useRef<HTMLDialogElement>(null);
  const open = useSearchParams()?.get("study") === lesson;

  useEffect(() => {
    if (open && dialog.current && !dialog.current.open) dialog.current.showModal();
  }, [open]);

  if (!open) return null;

  return (
    <dialog
      ref={dialog}
      className="fixed m-auto max-h-[90dvh] w-[min(38rem,94vw)] overflow-auto rounded-xl border border-stone-200 bg-white p-0 shadow-xl backdrop:bg-black/35"
      aria-label={t("title")}
      onClose={() => {
        const url = new URL(window.location.href);
        if (url.searchParams.get("study") === lesson) {
          url.searchParams.delete("study");
          window.history.replaceState(null, "", url);
        }
      }}
    >
      <header className="sticky top-0 z-10 flex items-center justify-between border-b bg-white px-5 py-3">
        <h2 className="text-lg font-semibold text-stone-900">{t("title")}</h2>
        <button
          type="button"
          className="rounded p-2 hover:bg-stone-100"
          aria-label={t("close")}
          onClick={() => dialog.current?.close()}
        >
          <X size={16} />
        </button>
      </header>
      <div className="p-5">
        <StudySession.Provider value={session}>
          <StudyDesk lesson={lesson} model={model} temporary={Boolean(session)} />
        </StudySession.Provider>
      </div>
    </dialog>
  );
}
