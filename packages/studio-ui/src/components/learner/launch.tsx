"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { BookOpenCheck, X } from "lucide-react";
import type { AIModelSelection } from "../../types";
import { StudyDesk } from "./desk";
import { useModelCatalog } from "../../hooks/course-studio/use-model-catalog";
import { StudySession, useStudyText } from "./common";

function observeLocation(listener: () => void) {
  window.addEventListener("popstate", listener);
  return () => window.removeEventListener("popstate", listener);
}

function HomeDesk() {
  const { selectedTextModel, selectedTextOption } = useModelCatalog();
  return (
    <StudyDesk model={selectedTextOption?.enabled ? selectedTextModel : null} />
  );
}

export function LearningEntry({
  lesson,
  model,
  session,
  home = false,
}: {
  session?: string;
  lesson?: string;
  model?: AIModelSelection | null;
  home?: boolean;
}) {
  const t = useStudyText(),
    dialog = useRef<HTMLDialogElement>(null);
  const deepLink = useSyncExternalStore(
    observeLocation,
    () =>
      Boolean(
        lesson &&
          new URLSearchParams(window.location.search).get("study") === lesson,
      ),
    () => false,
  );
  const [manual, setOpen] = useState<boolean | null>(null);
  const open = manual ?? deepLink;
  useEffect(() => {
    if (open && !dialog.current?.open) dialog.current?.showModal();
  }, [open]);
  return (
    <>
      <button
        type="button"
        title={t("title")}
        aria-label={t("title")}
        onClick={() => setOpen(true)}
        className={
          home
            ? "inline-flex items-center gap-2 rounded-md border border-stone-300 bg-white px-3 py-2 text-sm font-medium text-stone-800 hover:bg-stone-100"
            : "inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-stone-600 hover:bg-stone-100 focus-visible:ring-2 focus-visible:ring-stone-500"
        }
      >
        <BookOpenCheck aria-hidden size={17} />
        {home && t("title")}
      </button>
      {open && (
        <dialog
          ref={dialog}
          className="fixed m-auto max-h-[90dvh] w-[min(38rem,94vw)] overflow-auto rounded-xl border border-stone-200 bg-white p-0 shadow-xl backdrop:bg-black/35"
          aria-label={t("title")}
          onClose={() => {
            setOpen(false);
            const url = new URL(window.location.href);
            if (lesson && url.searchParams.get("study") === lesson) {
              url.searchParams.delete("study");
              window.history.replaceState(window.history.state, "", url);
            }
          }}
        >
          <header className="sticky top-0 z-10 flex items-center justify-between border-b bg-white px-5 py-3">
            <h2 className="text-lg font-semibold text-stone-900">
              {t("title")}
            </h2>
            <button
              className="rounded p-2 hover:bg-stone-100"
              aria-label={t("close")}
              onClick={() => dialog.current?.close()}
            >
              <X size={16} />
            </button>
          </header>
          <div className="p-5">
            <StudySession.Provider value={session}>
              {home ? (
                <HomeDesk />
              ) : (
                <StudyDesk
                  lesson={lesson}
                  model={model}
                  temporary={Boolean(session)}
                />
              )}
            </StudySession.Provider>
          </div>
        </dialog>
      )}
    </>
  );
}
