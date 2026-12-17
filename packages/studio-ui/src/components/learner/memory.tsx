"use client";

import { Brain, Check, Plus, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { AIModelSelection } from "../../types";
import type {
  MemoryKind,
  MemoryNote,
  MemoryPreview,
  MemorySettings,
  MemoryView,
} from "../../lib/learner-api";
import {
  button,
  field,
  label,
  primary,
  StudyStatus,
  useCommand,
  useLearning,
  useStudyText,
} from "./common";
import { DeadlineCard } from "./memory-controls";
import { StudyDesk } from "./desk";
import { ProgressPanel, SuggestedStyle } from "./progress-panel";

const types = {
  preference: "memoryPreference",
  background: "memoryBackground",
  goal: "memoryGoal",
  difficulty: "memoryDifficulty",
  budget: "memoryBudget",
} as const;
const kinds = Object.keys(types) as MemoryKind[];
type Context = { lesson?: string; model?: AIModelSelection | null };

function Switch({
  title,
  help,
  onChange,
  checked,
  disabled,
}: {
  title: string;
  help?: string;
  checked: boolean;
  onChange: () => void;
  disabled: boolean;
}) {
  return (
    <label className="flex cursor-pointer items-start justify-between gap-4 py-3">
      <span className="min-w-0">
        <span className="block text-sm font-medium">{title}</span>
        {help && (
          <span className="mt-1 block text-xs leading-5 text-stone-600 dark:text-stone-300">
            {help}
          </span>
        )}
      </span>
      <input
        type="checkbox"
        role="switch"
        aria-label={title}
        className="mt-0.5 size-5 shrink-0 accent-sky-700"
        checked={checked}
        onChange={onChange}
        disabled={disabled}
      />
    </label>
  );
}

function Editor({
  note,
  close,
  save,
  busy,
}: {
  note?: MemoryNote;
  close: () => void;
  busy: boolean;
  save: (
    value: Pick<MemoryNote, "kind" | "topic" | "content" | "expires_at">,
  ) => void;
}) {
  const t = useStudyText();
  const [kind, setKind] = useState<MemoryKind>(note?.kind ?? "preference");
  const [topic, setTopic] = useState(note?.topic ?? "");
  const [content, setContent] = useState(note?.content ?? "");
  const [originalDay] = useState(() => {
    if (!note?.expires_at) return "";
    const d = new Date(note.expires_at * 1000 - 1);
    return [
      d.getFullYear(),
      String(d.getMonth() + 1).padStart(2, "0"),
      String(d.getDate()).padStart(2, "0"),
    ].join("-");
  });
  const [end, setEnd] = useState(originalDay);
  return (
    <form
      className="grid gap-3 rounded-lg border border-stone-200 p-3"
      onSubmit={(e) => {
        e.preventDefault();
        // Editing the wording in another time zone must not move the deadline.
        let expiry = note?.expires_at ?? null;
        if (end !== originalDay) {
          const date = end ? new Date(end + "T00:00:00") : null;
          if (date) date.setDate(date.getDate() + 1);
          expiry = date ? Math.floor(date.valueOf() / 1000) : null;
        }
        save({
          kind,
          topic: topic.trim(),
          content: content.trim(),
          expires_at: expiry,
        });
      }}
    >
      <label className={label}>
        {t("memoryType")}
        <select
          className={field}
          value={kind}
          onChange={(e) => setKind(e.target.value as MemoryKind)}
        >
          {kinds.map((k) => (
            <option key={k} value={k}>
              {t(types[k])}
            </option>
          ))}
        </select>
      </label>
      <label className={label}>
        {t("memoryTopic")}
        <input
          value={topic}
          maxLength={80}
          className={field}
          onChange={(e) => setTopic(e.target.value)}
        />
      </label>
      <label className={label}>
        {t("memoryEnd")}
        <input
          type="date"
          className={field + " min-w-0"}
          value={end}
          onChange={(e) => setEnd(e.target.value)}
          required={kind === "budget"}
        />
      </label>
      <label className={label}>
        {t("memoryContent")}
        <textarea
          value={content}
          maxLength={180}
          rows={3}
          className={field}
          onChange={(e) => setContent(e.target.value)}
        />
      </label>
      <div className="flex justify-end gap-2">
        <button type="button" className={button} onClick={close}>
          {t("memoryCancel")}
        </button>
        <button
          type="submit"
          disabled={busy || !content.trim()}
          className={primary}
        >
          {t("memorySave")}
        </button>
      </div>
    </form>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="grid gap-3">
      <h3 className="text-sm font-semibold">{title}</h3>
      {children}
    </section>
  );
}

function Contents({ lesson, model }: Context) {
  const api = useLearning(),
    t = useStudyText(),
    cmd = useCommand();
  const [view, setView] = useState<MemoryView | null>(null);
  const [error, setError] = useState("");
  const [editing, edit] = useState<MemoryNote | "new" | null>(null);
  const [preview, setPreview] = useState<MemoryPreview | null>(null);
  const [notice, setNotice] = useState("");
  const [review, showReview] = useState(false);
  useEffect(() => {
    let active = true;
    api
      .memory(lesson)
      .then((data) => {
        if (active) setView(data);
      })
      .catch((e) => {
        if (active) setError(String(e));
      });
    return () => {
      active = false;
    };
  }, [api, lesson]);
  async function refresh(message?: string) {
    setView(await api.memory(lesson));
    setNotice(message ?? t("memoryUpdated"));
  }
  if (!view) return <StudyStatus busy={!error} error={error} />;
  const s = view.settings;
  function toggle(
    key: keyof Pick<
      MemorySettings,
      "enabled" | "collect" | "paused" | "transfer"
    >,
  ) {
    setNotice("");
    void cmd.run(async () => {
      await api.memorySettings({ ...s, [key]: !s[key] }, lesson);
      setPreview(null);
      await refresh();
    });
  }
  const last = view.notes.filter((n) => n.used);
  return (
    <div className="grid gap-5">
      <p className="text-sm leading-6 text-stone-600 dark:text-stone-300">
        {t("memoryIntro")}
      </p>
      <div className="divide-y divide-stone-200 border-y border-stone-200 dark:divide-stone-700 dark:border-stone-700">
        <Switch
          checked={s.enabled}
          title={t("memoryRead")}
          help={t("memoryReadHelp")}
          onChange={() => toggle("enabled")}
          disabled={cmd.busy}
        />
        <Switch
          checked={s.collect}
          title={t("memoryLearn")}
          help={t("memoryLearnHelp")}
          onChange={() => toggle("collect")}
          disabled={cmd.busy}
        />
        {s.enabled && (
          <Switch
            checked={!!s.transfer}
            title={t("memoryTransfer")}
            help={t("memoryTransferHelp")}
            onChange={() => toggle("transfer")}
            disabled={cmd.busy}
          />
        )}
        {lesson && (
          <Switch
            checked={s.paused}
            title={t("memoryPause")}
            help={s.paused ? t("memoryPaused") : undefined}
            onChange={() => toggle("paused")}
            disabled={cmd.busy}
          />
        )}
      </div>
      {s.enabled && !view.preferences.personalize && (
        <p className="text-sm">{t("memoryOff")}</p>
      )}
      <div aria-live="polite" className="empty:hidden">
        {cmd.busy || cmd.error ? (
          <StudyStatus busy={cmd.busy} error={cmd.error} />
        ) : (
          notice && (
            <p className="flex items-center gap-1 text-xs">
              <Check className="size-4" />
              {notice}
            </p>
          )
        )}
      </div>
      {lesson &&
        s.enabled &&
        !s.paused &&
        (last.length > 0 ||
          view.used_checks.length > 0 ||
          view.used_preference) && (
          <Section title={t("memoryLatest")}>
            <ul className="grid list-disc gap-1 rounded-lg bg-sky-50 p-4 pl-7 text-sm text-sky-950 dark:bg-sky-950 dark:text-sky-100">
              {view.used_preference && (
                <li>{view.preferences.teaching_preference}</li>
              )}
              {last.map((n) => (
                <li key={n.id}>{n.content}</li>
              ))}
              {view.used_checks.map((n, i) => (
                <li key={i}>{n.title}</li>
              ))}
            </ul>
          </Section>
        )}
      {s.collect && !s.paused && !!view.proposals?.length && (
        <Section title={t("confirmLimits")}>
          <p className="text-xs">{t("limitNotice")}</p>
          {view.proposals.map((item) => (
            <DeadlineCard
              key={item.id}
              item={item}
              version={s.version}
              refresh={refresh}
            />
          ))}
        </Section>
      )}
      {!!view.suggestions?.length && !s.paused && (
        <Section title={t("memorySuggestions")}>
          {view.suggestions.map((item) => (
            <SuggestedStyle
              key={item.id}
              item={item}
              version={s.version}
              refresh={refresh}
            />
          ))}
        </Section>
      )}
      <Section title={t("memoryStored")}>
        <span id="memory-editor-start" className="scroll-mt-20" />
        {editing ? (
          <Editor
            key={editing === "new" ? "new" : editing.id}
            busy={cmd.busy}
            note={editing === "new" ? undefined : editing}
            close={() => edit(null)}
            save={(item) =>
              void cmd.run(async () => {
                await api.remember(
                  item,
                  editing === "new" ? undefined : editing,
                );
                edit(null);
                await refresh();
              })
            }
          />
        ) : (
          <button
            type="button"
            className={button + " flex w-fit items-center gap-1"}
            onClick={() => edit("new")}
          >
            <Plus className="size-4" />
            {t("memoryAdd")}
          </button>
        )}
        {!view.notes.length && !editing && (
          <p className="text-sm text-stone-500">{t("memoryEmpty")}</p>
        )}
        <ul className="grid divide-y divide-stone-200 dark:divide-stone-700">
          {view.notes.map((n) => (
            <li className="min-w-0 space-y-2 py-3" key={n.id}>
              <div className="text-xs font-medium text-stone-600 dark:text-stone-300">
                {t(types[n.kind])} · {n.topic || t("memoryAll")}
              </div>
              <p className="whitespace-pre-wrap text-sm">{n.content}</p>
              <div className="flex flex-wrap items-center gap-3 text-xs">
                <span className="mr-auto text-stone-500 dark:text-stone-300">
                  {n.lesson_id ? (
                    <a
                      className="underline"
                      target="_blank"
                      rel="noopener"
                      href={"/studio?lesson=" + encodeURIComponent(n.lesson_id)}
                    >
                      {t("memorySource")}
                    </a>
                  ) : (
                    t("memoryManual")
                  )}
                  {" · "}
                  {new Date(n.recorded_at).toLocaleDateString()}
                  {n.expires_at &&
                    " · " +
                      t("memoryUntil") +
                      " " +
                      new Date(n.expires_at * 1000 - 1).toLocaleDateString()}
                </span>
                {n.can_undo && (
                  <button
                    type="button"
                    disabled={cmd.busy}
                    className="py-1 font-medium underline"
                    onClick={() =>
                      void cmd.run(async () => {
                        await api.undoMemory(n);
                        edit(null);
                        await refresh();
                      })
                    }
                  >
                    {t("memoryUndo")}
                  </button>
                )}
                <button
                  type="button"
                  disabled={cmd.busy}
                  className="py-1 font-medium underline"
                  onClick={() => {
                    edit(n);
                    document
                      .getElementById("memory-editor-start")
                      ?.scrollIntoView();
                  }}
                >
                  {t("memoryEdit")}
                </button>
                <button
                  type="button"
                  disabled={cmd.busy}
                  className="py-1 text-rose-700 dark:text-rose-300"
                  onClick={() => {
                    if (window.confirm(t("memoryConfirm")))
                      void cmd.run(async () => {
                        await api.forgetMemory(n);
                        edit(null);
                        await refresh();
                      });
                  }}
                >
                  {t("memoryForget")}
                </button>
              </div>
            </li>
          ))}
        </ul>
      </Section>
      <ProgressPanel
        lesson={lesson}
        model={model}
        view={view}
        refresh={refresh}
      />
      {lesson && s.collect && !s.paused && (
        <Section title={t("memoryBackfill")}>
          {!model ? (
            <p className="text-sm">{t("noStudyModel")}</p>
          ) : !preview ? (
            <button
              type="button"
              className={button}
              disabled={cmd.busy}
              onClick={() =>
                void cmd.run(async () =>
                  setPreview(await api.memoryPreview(lesson, 0)),
                )
              }
            >
              {t("memoryPreview")}
            </button>
          ) : (
            <>
              {preview.messages.length ? (
                <>
                  <p className="text-sm">
                    {t("memoryModel")} · {model.model}
                  </p>
                  <ol className="max-h-48 list-decimal space-y-1 overflow-y-auto pl-5 text-sm">
                    {preview.messages.map((m, i) => (
                      <li key={i}>{m}</li>
                    ))}
                  </ol>
                  <button
                    className={primary}
                    type="button"
                    disabled={cmd.busy}
                    onClick={() =>
                      void cmd.run(async (id) => {
                        const { added } = await api.importMemory(
                          lesson,
                          model,
                          preview,
                          id,
                        );
                        setPreview(
                          preview.more
                            ? await api.memoryPreview(
                                lesson,
                                preview.offset + preview.messages.length,
                              )
                            : null,
                        );
                        await refresh(t("memoryAdded") + " " + added);
                      }, preview.token)
                    }
                  >
                    {t("memoryImport")}
                  </button>
                </>
              ) : (
                <p className="text-sm">{t("memoryNoMessages")}</p>
              )}
              {preview.more && (
                <button
                  type="button"
                  disabled={cmd.busy}
                  className={button}
                  onClick={() =>
                    void cmd.run(async () =>
                      setPreview(
                        await api.memoryPreview(
                          lesson,
                          preview.offset + preview.messages.length,
                        ),
                      ),
                    )
                  }
                >
                  {t("memoryNext")}
                </button>
              )}
            </>
          )}
        </Section>
      )}
      {lesson && (
        <>
          <button
            type="button"
            aria-expanded={review}
            className={button}
            onClick={() => showReview(!review)}
          >
            {t("memoryReview")}
          </button>
          {review && (
            <StudyDesk lesson={lesson} model={model} temporary={false} />
          )}
        </>
      )}
    </div>
  );
}

export function MemoryDialog({
  lesson,
  model,
  close,
}: Context & { close: () => void }) {
  const t = useStudyText(),
    ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (el && !el.open) el.showModal();
  }, []);
  return (
    <dialog
      ref={ref}
      onClose={close}
      aria-label={t("memory")}
      className="fixed m-auto max-h-[88dvh] w-[min(94vw,36rem)] overflow-y-auto rounded-xl border border-stone-200 bg-white text-left text-stone-900 shadow-xl backdrop:bg-black/35 dark:border-stone-700 dark:bg-stone-900 dark:text-stone-100"
    >
      <div className="sticky top-0 z-10 flex items-center gap-2 border-b border-stone-200 bg-inherit px-5 py-3 dark:border-stone-700">
        <Brain className="size-5" aria-hidden />
        <h2 className="flex-1 text-base font-semibold">{t("memory")}</h2>
        <button
          type="button"
          className="rounded p-2 hover:bg-stone-100 dark:hover:bg-stone-800"
          aria-label={t("close")}
          onClick={() => ref.current?.close()}
        >
          <X className="size-4" />
        </button>
      </div>
      <div className="break-words p-5 [overflow-wrap:anywhere]">
        <Contents key={lesson} lesson={lesson} model={model} />
      </div>
    </dialog>
  );
}
