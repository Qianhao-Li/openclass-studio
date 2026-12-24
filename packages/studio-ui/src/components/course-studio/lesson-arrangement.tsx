"use client";

import { createPortal } from "react-dom";
import { memo, useEffect, useRef, useState } from "react";
import { markdownToChatHtml } from "../../lib/markdown";

import { useStudioApi } from "../../contexts/studio-api-context";

const labels = {
  en: {
    sources: "Choose source visibility",
    reading: "Reading materials",
    showSources: "Show sources and continue",
    hideSources: "Hide sources and continue",
    label: "Lesson composition",
    planning: "Planning",
    dialogue: "Writing exchanges",
    board: "Writing board",
    review: "Reviewing",
    saving: "Preparing to save",
    committing: "Saving",
    completed: "Saved",
    pause: "Pausing",
    paused: "Paused",
    discard: "Cancelling",
    count: "Exchanges",
    batches: "Batches",
    stages: "Board steps",
    readFull: "Read full step",
    boardParts: "Board items",
    recentExcerpts: "Recent excerpts",
    partNumber: "Step",
    loadingStep: "Loading step…",
    liveBoard: "Board draft",
    notFinal: "Review pending",
    retained: "Draft retained. Resume to continue from the last saved step.",
    savingLayout: "Checking the full document and saving…",
    draftCounts: "Board sections and exchanges are drafts until saved.",
    draftNote: "Draft for review. The saved lesson will appear on the board.",
    reviewed: "Reviewed",
    explanation: "Explanation",
    boardText: "Board",
    preview: "View recent drafts",
    resume: "Resume",
    pauseAction: "Pause",
    discardAction: "Cancel lesson task",
    confirmDiscard:
      "Discard the unfinished draft? Saved lessons will be preserved.",
    reload: "Reload saved lesson",
    error: "Please retry.",
    processing: "Working",
  },
  "zh-CN": {
    sources: "请选择学生可见的出处范围",
    reading: "核对资料",
    showSources: "显示出处并继续",
    hideSources: "隐藏出处并继续",
    label: "课程编排",
    planning: "正在规划",
    dialogue: "编写问答",
    board: "补充板书",
    review: "复核课程",
    saving: "准备保存",
    committing: "保存中",
    completed: "已保存",
    pause: "暂停中",
    paused: "已暂停，可续做",
    discard: "正在取消",
    count: "对话",
    batches: "批次",
    stages: "板书",
    readFull: "查看分段全文",
    boardParts: "板书分项",
    recentExcerpts: "最近的片段",
    partNumber: "段落",
    loadingStep: "正在读取…",
    liveBoard: "板书草稿",
    notFinal: "待复核",
    retained: "草稿已保留，继续后将从上次保存的步骤接着处理。",
    savingLayout: "正在检查整页排版并保存…",
    draftCounts: "板书和对话的计数表示草稿进度，保存后才会写入课程。",
    draftNote: "这是待复核的草稿，保存后可在板书中查看定稿。",
    reviewed: "复核",
    explanation: "讲解",
    boardText: "板书",
    preview: "查看最近的草稿",
    resume: "继续编排",
    pauseAction: "暂停",
    discardAction: "取消编排",
    confirmDiscard: "取消编排并丢弃当前草稿？已保存的课程不受影响。",
    reload: "查看已保存的课程",
    error: "操作失败，请重试。",
    processing: "处理中",
  },
  fr: {
    sources: "Choisir la visibilité des sources",
    reading: "Vérification des supports",
    showSources: "Afficher les sources et continuer",
    hideSources: "Masquer les sources et continuer",
    label: "Composition du cours",
    planning: "Planification",
    dialogue: "Rédaction des échanges",
    board: "Écriture au tableau",
    review: "Révision",
    saving: "Préparation",
    committing: "Enregistrement",
    completed: "Enregistré",
    pause: "Mise en pause",
    paused: "En pause",
    discard: "Annulation",
    count: "Échanges",
    batches: "Lots",
    stages: "Étapes",
    readFull: "Lire une étape en entier",
    boardParts: "Parties du tableau",
    recentExcerpts: "Extraits récents",
    partNumber: "Étape",
    loadingStep: "Chargement…",
    liveBoard: "Brouillon du tableau",
    notFinal: "À vérifier",
    retained: "Brouillon conservé. Reprenez à la dernière étape enregistrée.",
    savingLayout: "Vérification de la mise en page et enregistrement…",
    draftCounts: "Les compteurs indiquent les brouillons en attente de sauvegarde.",
    draftNote: "Brouillon en cours de vérification. Le cours enregistré apparaîtra sur le tableau.",
    reviewed: "Relu",
    explanation: "Explication",
    boardText: "Tableau",
    preview: "Voir le brouillon récent",
    resume: "Reprendre",
    pauseAction: "Pause",
    discardAction: "Annuler la tâche",
    confirmDiscard:
      "Abandonner ce brouillon ? Les cours enregistrés seront conservés.",
    reload: "Recharger le cours",
    error: "Réessayez.",
    processing: "En cours",
  },
};

type Job = NonNullable<
  Awaited<ReturnType<ReturnType<typeof useStudioApi>["lessonArrangement"]>>
>;

const DraftText = memo(function DraftText({ text }: { text: string }) {
  return <div className="min-w-0 overflow-x-auto break-words text-sm leading-6"
    dangerouslySetInnerHTML={{ __html: markdownToChatHtml(text) }} />;
});

export function LessonArrangement({
  packageId,
  lesson,
  repository,
  busy,
  disabled,
  onResume,
}: {
  packageId: string;
  lesson: string;
  repository?: string | null;
  busy: boolean;
  disabled: boolean;
  onResume: (id: string) => void | Promise<void>;
}) {
  const language =
    typeof document === "undefined" ? "en" : document.documentElement.lang;
  const messages = language.startsWith("zh")
    ? labels["zh-CN"]
    : language.startsWith("fr")
      ? labels.fr
      : labels.en;
  const t = (key: keyof typeof messages) => messages[key];
  const api = useStudioApi();
  const [job, setJob] = useState<Job | null>(null);
  const [action, setAction] = useState<"pause" | "discard" | "resume" | null>(
    null,
  );
  const [error, setError] = useState("");
  const [showSaved, setShowSaved] = useState(false);
  const [reading, setReading] = useState(false);
  const [step, setStep] = useState(0);
  const [full, setFull] = useState<Job | null>(null);
  const available = job?.available_steps;
  const activeStep = reading && (available ? available.includes(step) : step <= (job?.done ?? 0)) ? step : 0;
  const explained = job?.done;
  const jobId = job?.id;
  const written = job?.board_steps;
  const checked = job?.reviewed;
  const phase = job?.status;
  const loadError = t("error");
  useEffect(() => {
    if (!activeStep || !jobId || phase === "completed") return;
    // Load one complete step on demand. Polls keep using the small preview.
    const controller = new AbortController();
    void api.lessonArrangement(lesson, repository, undefined, controller.signal, activeStep)
      .then((next) => {
        if (controller.signal.aborted || next?.id !== jobId) return;
        if (next.drafts?.[0]?.number === activeStep) setFull(next);
        else setStep(0);
      }).catch(() => {
        if (!controller.signal.aborted) {
          setStep(0);
          setError(loadError);
        }
      });
    return () => controller.abort();
  }, [activeStep, api, checked, explained, jobId, lesson, phase, repository, written, loadError]);
  const [refresh, setRefresh] = useState(0);
  const sequence = useRef(0);
  const seen = useRef<string | null>(null);

  useEffect(() => {
    let closed = false;
    const controller = new AbortController();
    let timer: number | undefined;
    async function read() {
      const ticket = ++sequence.current;
      let monitor = busy;
      try {
        const next = await api.lessonArrangement(
          lesson,
          repository,
          undefined,
          controller.signal,
        );
        if (closed || ticket !== sequence.current) return;
        const running = Boolean(
          next && next.status !== "paused" && next.status !== "completed",
        );
        if (next?.status === "running")
          setAction((current) => current === "resume" ? null : current);
        if (running && next && !busy) seen.current = next.id;
        if (next?.status === "completed" && seen.current === next.id && !busy)
          setShowSaved(true);
        if (!next || next.status !== "completed") setShowSaved(false);
        setJob(next);
        monitor = monitor || running;
      } catch {
        // Do not disturb a live chat if the independent status request failed.
        monitor = monitor || Boolean(seen.current);
      } finally {
        if (!closed && monitor) timer = window.setTimeout(read, 1500);
      }
    }
    void read();
    return () => {
      closed = true;
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [api, lesson, repository, busy, refresh]);

  async function control(kind: "pause" | "discard" | "resume", choice = "") {
    if (!job || action) return;
    setAction(kind);
    setError("");
    ++sequence.current;
    try {
      if (kind === "resume") {
        seen.current = null;
        setRefresh((value) => value + 1);
        await onResume(job.id + choice);
      } else {
        const next = await api.lessonArrangement(lesson, repository, {
          id: job.id,
          action: kind,
        });
        setJob(next);
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : t("error"));
    } finally {
      setAction((current) => current === kind ? null : current);
      setRefresh((value) => value + 1);
    }
  }

  if (!job || (job.status === "completed" && !showSaved)) return null;
  const drafts = activeStep
    ? full?.id === job.id && full.drafts?.[0]?.number === activeStep ? full.drafts : []
    : job.drafts;
  // A read-only projection, scoped to this board. It cannot enter the editor,
  // undo history, exports, or the formal document before the atomic commit.
  const previewHost = typeof document === "undefined" ? null
    : document.getElementById("lesson-draft-" + JSON.stringify([packageId, lesson]));
  const boardDrafts = drafts?.filter(d => d.board) ?? [];
  const paused = job.status === "paused";
  const reviewing = job.stage === "review";
  const writing = job.stage === "board";
  const progress = reviewing ? job.reviewed : writing ? job.board_steps : job.done;
  const total = writing ? job.board_total : job.total;
  const saving = job.status === "committing" || job.status === "completed";
  const button =
    "rounded-lg border border-gray-300 px-2.5 py-1.5 text-xs font-medium disabled:opacity-50";
  return (
    <section
      data-testid="lesson-arrangement"
      aria-label={t("label")}
      className="mt-2 space-y-2 rounded-xl border border-gray-200 bg-gray-50 p-3 text-xs text-gray-800"
    >
      {previewHost && job.status !== "completed" && boardDrafts.length > 0 && createPortal(
        <details open key={job.id} data-testid="live-board-draft"
          className="border-b border-stone-200 bg-white text-gray-900">
          <summary className="sticky top-0 z-10 cursor-pointer bg-stone-50 px-5 py-3 text-sm font-semibold">
            {t("liveBoard")} <span className="ml-2 text-xs font-normal text-amber-800">{t("notFinal")}</span>
            <span className="float-right font-normal tabular-nums">
              {paused ? t("paused") : t(job.stage)} {progress}{total ? " / " + total : ""}
            </span>
          </summary>
          <div className="mx-auto max-w-4xl space-y-5 px-6 py-4">
            {boardDrafts.map(d => <article key={d.number} className="space-y-2">
              <h4 className="text-xs font-medium text-emerald-800">{t("partNumber")} {d.number} {d.prompt}</h4>
              <DraftText text={d.board} />
            </article>)}
          </div>
        </details>, previewHost)}
      <div
        className="flex flex-wrap items-center justify-between gap-1"
        role="status"
      >
        <span className="font-semibold">
          {job.skill ? "OpenClass Course" : t("label")}
        </span>
        <span>
          {action
            ? t("processing")
            : t(
                job.status === "running" || job.stage === "sources"
                  ? job.stage
                  : job.status,
              )}
        </span>
      </div>
      {job.status === "completed" ? (
        <button
          type="button"
          className={button}
          onClick={() => window.location.reload()}
        >
          {t("reload")}
        </button>
      ) : (
        <>
          <div className="flex flex-wrap gap-x-3 gap-y-1 tabular-nums">
            <span>
              {t("count")} {job.done}
              {job.total ? " / " + job.total : ""}
            </span>
            {!available && <span>{t("batches")} {job.batches}</span>}
            <span>
              {available ? t("boardParts") : t("stages")} {job.board_steps}
              {job.board_total ? " / " + job.board_total : ""}
            </span>
            <span>
              {t("reviewed")} {job.reviewed ?? 0}
            </span>
          </div>
          <p className="leading-5 text-gray-600">
            {paused ? t("retained") : saving || job.stage === "saving" ? t("savingLayout") : t("draftCounts")}
          </p>
          {!!total && !saving && (
            <progress
              value={progress}
              max={total}
              aria-label={t(reviewing ? "reviewed" : writing ? (available ? "boardParts" : "stages") : "count")}
              className="block h-1.5 w-full accent-emerald-700"
            />
          )}
          {job.preview.length > 0 && (
            <details onToggle={(event) => {
              setReading(event.currentTarget.open);
              if (!event.currentTarget.open) { setFull(null); setStep(0); }
            }}>
              <summary className="cursor-pointer text-gray-600">
                {t("preview")}
              </summary>
              {reading && !!job.drafts?.length && (
                <label className="mt-2 flex items-center gap-2 text-gray-700">
                  {t("readFull")}
                  <select aria-label={t("readFull")} className="min-w-0 rounded-md border border-gray-300 bg-white px-2 py-1.5"
                    value={activeStep} onChange={(event) => {
                      setFull(null);
                      setStep(Number(event.target.value));
                    }}>
                    <option value={0}>{t("recentExcerpts")}</option>
                    {(available ?? Array.from({length: job.done}, (_, i) => i + 1)).map((number) => (
                      <option key={number} value={number}>{t("partNumber")} {number}</option>
                    ))}
                  </select>
                </label>
              )}
              {job.drafts?.length ? reading && (
                <div key={activeStep} data-testid="lesson-draft-reading" tabIndex={0}
                  className="mt-2 max-h-[min(38vh,24rem)] space-y-3 overflow-y-auto overscroll-contain rounded-lg border border-gray-200 bg-white p-3">
                  <p className="text-gray-600">{t("draftNote")}</p>
                  {!drafts?.length && <p role="status">{t("loadingStep")}</p>}
                  {drafts?.map((draft) => (
                    <article key={draft.number} className="space-y-1 border-t border-gray-100 pt-2">
                      <h4 className="break-words text-sm font-semibold">{draft.number}. {draft.prompt || t("explanation")}</h4>
                      {draft.board && <><p className="font-medium text-gray-600">{t("boardText")}</p><DraftText text={draft.board} /></>}
                      {draft.answer && <><p className="font-medium text-gray-600">{t("explanation")}</p><DraftText text={draft.answer} /></>}
                    </article>
                  ))}
                </div>
              ) : job.preview.map((item, i) => (
                <div
                  key={i}
                  className="mt-1 whitespace-pre-wrap break-words border-l-2 border-gray-300 pl-2"
                >
                  {item}
                </div>
              ))}
            </details>
          )}
          {!saving && (
            <div className="flex flex-wrap gap-2">
              {paused && job.stage === "sources" ? (
                <>
                  <button
                    type="button"
                    className={button}
                    disabled={disabled || busy || !!action}
                    onClick={() => void control("resume", " show")}
                  >
                    {t("showSources")}
                  </button>
                  <button
                    type="button"
                    className={button}
                    disabled={disabled || busy || !!action}
                    onClick={() => void control("resume", " hide")}
                  >
                    {t("hideSources")}
                  </button>
                </>
              ) : paused ? (
                <button
                  type="button"
                  className={button}
                  disabled={disabled || busy || !!action}
                  onClick={() => void control("resume")}
                >
                  {t("resume")}
                </button>
              ) : (
                <button
                  type="button"
                  className={button}
                  disabled={!!action || job.status !== "running"}
                  onClick={() => void control("pause")}
                >
                  {t("pauseAction")}
                </button>
              )}
              <button
                type="button"
                className={button}
                disabled={!!action || job.status === "discard"}
                onClick={() => {
                  if (window.confirm(t("confirmDiscard")))
                    void control("discard");
                }}
              >
                {t("discardAction")}
              </button>
            </div>
          )}
        </>
      )}
      {error && (
        <p role="alert" className="break-words text-red-700">
          {error}
        </p>
      )}
    </section>
  );
}
