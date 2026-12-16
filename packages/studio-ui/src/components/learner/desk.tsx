"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useInterfaceLanguage } from "../../contexts/interface-language-context";
import type { AIModelSelection } from "../../types";
import {
  type Material,
  type MaterialRef,
  type Overview,
  type Preferences,
} from "../../lib/learner-api";
import { Practice } from "./practice";
import { StudyHistory } from "./history";
import {
  button,
  field,
  label,
  primary,
  StudyStatus,
  useCommand,
  useStudyText,
  useLearning,
} from "./common";

function Settings({
  prefs,
  onSave,
}: {
  prefs: Preferences;
  onSave: () => void;
}) {
  const t = useStudyText(),
    cmd = useCommand(),
    learning = useLearning();
  const [form, setForm] = useState(prefs);
  return (
    <details className="mt-4 border-t pt-3 text-sm">
      <summary>{t("preferences")}</summary>
      <form
        className="mt-3 grid gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          void cmd.run(async () => {
            setForm(
              await learning.prefs({
                ...form,
                timezone:
                  Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
              }),
            );
            onSave();
          });
        }}
      >
        <label className="flex gap-2">
          <input
            type="checkbox"
            checked={form.personalize}
            onChange={(e) =>
              setForm({ ...form, personalize: e.target.checked })
            }
          />
          {t("personalize")}
        </label>
        <label className={label}>
          {t("teachingPreference")}
          <input
            maxLength={500}
            className={field}
            value={form.teaching_preference}
            onChange={(e) =>
              setForm({ ...form, teaching_preference: e.target.value })
            }
          />
        </label>
        <label className={label}>
          {t("dailyLimit")}
          <input
            required
            min="1"
            max="50"
            type="number"
            className={field}
            value={form.daily_limit}
            onChange={(e) =>
              setForm({ ...form, daily_limit: Number(e.target.value) })
            }
          />
        </label>
        <button className={button} disabled={cmd.busy}>
          {t("save")}
        </button>
        <StudyStatus {...cmd} />
      </form>
    </details>
  );
}

export function StudyDesk({
  lesson,
  model,
  temporary = false,
}: {
  lesson?: string;
  temporary?: boolean;
  model?: AIModelSelection | null;
}) {
  const t = useStudyText(),
    { language } = useInterfaceLanguage(),
    cmd = useCommand(),
    learning = useLearning();
  const [tab, setTab] = useState<"study" | "history" | "review">("study");
  const [data, setData] = useState<Overview | null>(null),
    [loadError, setLoadError] = useState("");
  const [sources, setSources] = useState<Material[]>([]),
    [sourceError, setSourceError] = useState("");
  const [selected, setSelected] = useState(""),
    [chosen, setChosen] = useState<string[]>([]);
  const [title, setTitle] = useState(""),
    [planTitle, setPlanTitle] = useState("");
  const [ref, setRef] = useState<MaterialRef | undefined>(),
    [origin, setOrigin] = useState(lesson);
  const [created, setCreated] = useState("");
  const [reviewRequest, setReviewRequest] = useState(""),
    [suggestion, setSuggestion] = useState("");
  const seq = useRef(0);
  const refresh = useCallback(() => {
    const n = ++seq.current;
    learning
      .overview(lesson)
      .then((value) => {
        if (n === seq.current) {
          setData(value);
          setLoadError("");
        }
      })
      .catch((e) => {
        if (n === seq.current) setLoadError(e.message);
      });
  }, [lesson, learning]);
  useEffect(() => {
    refresh();
  }, [refresh]);
  const [sourceRetry, setSourceRetry] = useState(0);
  useEffect(() => {
    if (!lesson) return;
    let live = true;
    learning
      .materials(lesson)
      .then((items) => {
        if (live) {
          setSources(items);
          setSourceError("");
        }
      })
      .catch((e) => {
        if (live) setSourceError(e.message);
      });
    return () => {
      live = false;
    };
  }, [lesson, sourceRetry, learning]);
  const goals = data?.goals ?? [];
  const initial =
    (data?.plan?.goals ?? [])[0] ??
    goals.find((g) => g.lesson_id === lesson)?.id ??
    data?.due_ids[0] ??
    data?.recent_goal_id ??
    goals[0]?.id;
  const goal = goals.find((g) => g.id === (selected || initial));
  function selectMaterial(text: string, material: MaterialRef) {
    setRef(material);
    setOrigin(lesson ?? material.lesson_id);
    setTitle(text.slice(0, 240));
    setTab("study");
  }
  const reviewIds = chosen.filter((id) => goals.some((g) => g.id === id));
  return (
    <div className="grid min-w-0 gap-4 text-stone-900">
      <nav aria-label={t("title")} className="flex flex-wrap gap-2">
        {(["study", "review", "history"] as const)
          .filter((key) => !temporary || key !== "review")
          .map((key) => (
            <button
              key={key}
              className={tab === key ? primary : button}
              aria-pressed={tab === key}
              onClick={() => setTab(key)}
            >
              {t(key)}
              {key === "review" && data?.due_total
                ? " (" + data.due_total + ")"
                : ""}
            </button>
          ))}
      </nav>
      {!data && <StudyStatus busy={!loadError} error={loadError} />}
      {loadError && (
        <button className={button} onClick={refresh}>
          {t("retry")}
        </button>
      )}
      {tab === "history" && (
        <StudyHistory
          onGoal={(id) => {
            setSelected(id);
            setTab("study");
          }}
          onMaterial={selectMaterial}
        />
      )}
      {tab === "study" && data && (
        <>
          {lesson &&
            !temporary &&
            !data.plan &&
            data.preferences.personalize &&
            goals.some(
              (g) =>
                g.lesson_id !== lesson &&
                g.evidence_count &&
                (g.due || g.state === "practice" || g.last_hint_used),
            ) && (
              <button
                className={button}
                disabled={cmd.busy}
                onClick={() =>
                  void cmd.run(async () => {
                    const plan = await learning.reviewHere(lesson);
                    setSelected(plan.goals[0] ?? "");
                    refresh();
                  })
                }
              >
                {t("reviewHere")}
              </button>
            )}
          {data.plan && (
            <div className="rounded-lg bg-amber-50 p-3 text-sm">
              <strong>{data.plan.title}</strong>
              <ul>
                {data.plan.goals.map((id) => (
                  <li key={id}>
                    <button
                      className="text-left underline"
                      onClick={() => setSelected(id)}
                    >
                      {goals.find((g) => g.id === id)?.title}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {goals.length > 0 && (
            <label className={label}>
              {t("goal")}
              <select
                className={field}
                value={goal?.id ?? ""}
                onChange={(e) => setSelected(e.target.value)}
              >
                <option value="" disabled>
                  {t("choose")}
                </option>
                {goals.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.title} · {t(g.state)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {(origin || ref) && (
            <details
              open={!goals.length || Boolean(ref)}
              className="rounded-lg border border-stone-200 p-3"
            >
              <summary>{t("newGoal")}</summary>
              <form
                className="mt-3 grid gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!origin) return;
                  void cmd.run(
                    async (id) => {
                      const g = await learning.add(
                        id,
                        origin,
                        title.trim(),
                        ref,
                      );
                      setSelected(g.id);
                      setTitle("");
                      setRef(undefined);
                      refresh();
                    },
                    JSON.stringify([origin, title.trim(), ref]),
                  );
                }}
              >
                {lesson && (
                  <label className={label}>
                    {t("source")}
                    <select
                      className={field}
                      value={
                        ref &&
                        sources.some(
                          (v) =>
                            v.material.key === ref.key &&
                            v.material.lesson_id === ref.lesson_id,
                        )
                          ? ref.key
                          : ""
                      }
                      onChange={(e) => {
                        const m = sources.find(
                          (v) => v.material.key === e.target.value,
                        );
                        if (m) selectMaterial(m.title, m.material);
                        else setRef(undefined);
                      }}
                    >
                      <option value="">{t("goalOnly")}</option>
                      {sources.map((m) => (
                        <option key={m.material.key} value={m.material.key}>
                          {m.title}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {sourceError && (
                  <button
                    className={button}
                    type="button"
                    onClick={() => setSourceRetry((n) => n + 1)}
                  >
                    {t("retry")} · {sourceError}
                  </button>
                )}
                {ref && (
                  <span className="text-xs text-stone-600">
                    {t("selectedMaterial")} ·{" "}
                    <button
                      type="button"
                      className="underline"
                      onClick={() => setRef(undefined)}
                    >
                      {t("remove")}
                    </button>
                  </span>
                )}
                <label className={label}>
                  {t("goalName")}
                  <input
                    className={field}
                    required
                    maxLength={240}
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                  />
                </label>
                <button className={button} disabled={cmd.busy || !title.trim()}>
                  {t("saveGoal")}
                </button>
              </form>
            </details>
          )}
          {!goal && !origin && (
            <button className={button} onClick={() => setTab("history")}>
              {t("findPastCourse")}
            </button>
          )}
          {goal && (
            <Practice
              key={goal.id}
              goal={goal}
              lesson={lesson}
              model={model}
              language={language}
              refresh={refresh}
              onForget={() => setSelected("")}
            />
          )}
        </>
      )}
      {tab === "review" && data && (
        <section className="grid gap-3">
          <h3 className="font-semibold">
            {t("dueToday")} · {data.due_total}
          </h3>
          {data.due_ids.length ? (
            <ul className="grid gap-2">
              {data.due_ids.map((id) => (
                <li key={id}>
                  <button
                    className={button}
                    onClick={() => {
                      setSelected(id);
                      setTab("study");
                    }}
                  >
                    {goals.find((g) => g.id === id)?.title}
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm">{t("noDue")}</p>
          )}
          {goals.length > 0 && (
            <form
              className="grid gap-2 border-t pt-3"
              onSubmit={(e) => {
                e.preventDefault();
                void cmd.run(async () => {
                  const result = await learning.suggest(
                    reviewRequest,
                    language,
                    model,
                  );
                  setChosen(result.goals.filter((g) => !g.lesson_match_only).map((g) => g.id));
                  setCreated("");
                  setSuggestion(
                    result.goals.length
                      ? result.goals
                          .map(
                            (g) =>
                              (g.lesson_match_only ? t("memoryRelated")+" · " : "") +
                              g.title +
                              " · " +
                              t(g.state) +
                              (g.evidence_date
                                ? " · " +
                                  new Date(g.evidence_date).toLocaleDateString(
                                    language,
                                  )
                                : ""),
                          )
                          .join("\n")
                      : t("noReviewMatches"),
                  );
                });
              }}
            >
              <label className={label}>
                {t("describeReview")}
                <input
                  maxLength={1000}
                  className={field}
                  value={reviewRequest}
                  placeholder={t("reviewExample")}
                  onChange={(e) => setReviewRequest(e.target.value)}
                />
              </label>
              <button
                className={button}
                disabled={cmd.busy || !model || !reviewRequest.trim()}
              >
                {t("suggestReview")}
              </button>
              {suggestion && (
                <p role="status" className="whitespace-pre-line text-sm">
                  {suggestion}
                </p>
              )}
            </form>
          )}
          {goals.length > 0 && (
            <form
              className="grid gap-2 border-t pt-3"
              onSubmit={(e) => {
                e.preventDefault();
                if (!reviewIds.length) return;
                void cmd.run(
                  async (id) => {
                    const p = await learning.plan(
                      id,
                      planTitle.trim() || t("reviewCourse"),
                      reviewIds,
                    );
                    setCreated(p.lesson_id);
                  },
                  JSON.stringify([planTitle, reviewIds]),
                );
              }}
            >
              <fieldset className="grid gap-2">
                <legend className="mb-2 text-sm font-medium">
                  {t("selectReviewGoals")}
                </legend>
                {goals.map((g) => (
                  <label key={g.id} className="flex gap-2 text-sm">
                    <input
                      type="checkbox"
                      disabled={cmd.busy}
                      checked={reviewIds.includes(g.id)}
                      onChange={(e) => {
                        setCreated("");
                        setChosen(
                          e.target.checked
                            ? [...reviewIds, g.id]
                            : reviewIds.filter((id) => id !== g.id),
                        );
                      }}
                    />
                    {g.title}
                  </label>
                ))}
              </fieldset>
              <label className={label}>
                {t("courseName")}
                <input
                  className={field}
                  maxLength={240}
                  placeholder={t("reviewCourse")}
                  value={planTitle}
                  onChange={(e) => {
                    setCreated("");
                    setPlanTitle(e.target.value);
                  }}
                />
              </label>
              {created ? (
                <a
                  className={primary}
                  href={
                    "/studio?" +
                    new URLSearchParams({ lesson: created, study: created })
                  }
                  target="_blank"
                  rel="noopener"
                >
                  {t("openReview")}
                </a>
              ) : (
                <button
                  className={primary}
                  disabled={
                    cmd.busy || !reviewIds.length || reviewIds.length > 20
                  }
                >
                  {t("createReview")}
                </button>
              )}
            </form>
          )}
        </section>
      )}
      <StudyStatus {...cmd} />
      {data && (
        <p className="text-xs text-stone-600">
          {model ? t("studyModel") + " " + model.model : t("noStudyModel")}
        </p>
      )}
      {data && temporary && (
        <div className="border-t pt-3 text-sm">
          <p>{t(data.keeping ? "keptSession" : "temporaryPractice")}</p>
          {!data.keeping && data.goals.length > 0 && (
            <button
              className={button}
              disabled={cmd.busy}
              onClick={() =>
                void cmd.run(async () => {
                  await learning.keep();
                  refresh();
                })
              }
            >
              {t("keepPractice")}
            </button>
          )}
        </div>
      )}
      {data && !temporary && (
        <Settings
          key={data.preferences.version}
          prefs={data.preferences}
          onSave={refresh}
        />
      )}
    </div>
  );
}
