"use client";

import { useEffect, useState } from "react";
import { type Goal, type Check, type Score } from "../../lib/learner-api";
import type { AIModelSelection } from "../../types";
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

function AnswerCard({
  item,
  update,
}: {
  item: Check;
  update: (next: Check) => void;
}) {
  const t = useStudyText(),
    cmd = useCommand(),
    learning = useLearning();
  const [answer, setAnswer] = useState("");
  const [grade, setGrade] = useState<Score>("correct");
  const [reason, setReason] = useState("");
  const response =
    item.answer !== undefined && item.choices.length
      ? item.choices[Number(item.answer)]
      : item.answer;
  return (
    <article className="grid gap-3 rounded-xl border border-stone-200 bg-white p-4">
      <h4 className="whitespace-pre-wrap font-medium">{item.question}</h4>
      {item.answered_at ? (
        <>
          <p className="text-xs text-stone-600">
            <time dateTime={item.answered_at}>
              {new Date(item.answered_at).toLocaleString()}
            </time>{" "}
            · {t(item.hint ? "assisted" : "withoutHint")}
          </p>
          <p className="whitespace-pre-wrap text-sm">
            <strong>{t("yourAnswer")} </strong>
            {response}
          </p>
          <p className="text-sm font-medium">
            {item.method === "step" ? t("step") : <>{t(item.result!)} · {t(item.method === "repeat" ? "memoryRepeated" : item.method!)}</>}
          </p>
          <p className="whitespace-pre-wrap text-sm">{item.feedback}</p>
          <details open={item.mode === "recall"}>
            <summary>{t("reference")}</summary>
            <p className="whitespace-pre-wrap p-2 text-sm">{item.reference}</p>
          </details>
          <details open={item.mode === "recall" && item.result === "pending"}>
            <summary>{t("correctGrade")}</summary>
            <form
              className="mt-2 grid gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                void cmd.run(async () =>
                  update(
                    await learning.correct(
                      item.id,
                      item.version,
                      grade,
                      reason,
                    ),
                  ),
                );
              }}
            >
              <label className={label}>
                {t("yourVerdict")}
                <select
                  className={field}
                  value={grade}
                  onChange={(e) => setGrade(e.target.value as Score)}
                >
                  {(["correct", "partial", "incorrect", "void"] as const).map(
                    (x) => (
                      <option key={x} value={x}>
                        {t(x)}
                      </option>
                    ),
                  )}
                </select>
              </label>
              <label className={label}>
                {t("basis")}
                <input
                  required
                  maxLength={1200}
                  className={field}
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                />
              </label>
              <button className={button} disabled={cmd.busy || !reason.trim()}>
                {t("saveAssessment")}
              </button>
            </form>
          </details>
        </>
      ) : (
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            void cmd.run(async () =>
              update(await learning.answer(item.id, answer)),
            );
          }}
        >
          {item.choices.length ? (
            <fieldset className="grid gap-2">
              <legend className="sr-only">{t("yourAnswer")}</legend>
              {item.choices.map((v, i) => (
                <label key={v} className="flex items-start gap-2 text-sm">
                  <input
                    type="radio"
                    name={item.id}
                    checked={answer === String(i)}
                    onChange={() => setAnswer(String(i))}
                  />
                  {v}
                </label>
              ))}
            </fieldset>
          ) : (
            <label className={label}>
              {t("yourAnswer")}
              <textarea
                className={field}
                required
                value={answer}
                maxLength={6000}
                onChange={(e) => setAnswer(e.target.value)}
              />
            </label>
          )}
          {item.hint ? (
            <p className="text-sm">{item.hint}</p>
          ) : (
            item.has_hint && (
              <button
                className={button}
                type="button"
                disabled={cmd.busy}
                onClick={() =>
                  void cmd.run(async () => update(await learning.hint(item.id)))
                }
              >
                {t("hint")}
              </button>
            )
          )}
          <button className={primary} disabled={cmd.busy || !answer.trim()}>
            {t("submitAnswer")}
          </button>
        </form>
      )}
      <StudyStatus {...cmd} />
    </article>
  );
}

export function Practice({
  goal,
  lesson,
  model,
  language,
  refresh,
  onForget,
}: {
  goal: Goal;
  lesson?: string;
  model?: AIModelSelection | null;
  language: string;
  refresh: () => void;
  onForget: () => void;
}) {
  const t = useStudyText(),
    cmd = useCommand(),
    learning = useLearning();
  const [usePassage, setUsePassage] = useState(Boolean(goal.material));
  const [checks, setChecks] = useState<Check[]>([]);
  const [active, setActive] = useState<string>("");
  const [loading, setLoading] = useState(true),
    [error, setError] = useState("");
  const [reload, setReload] = useState(0),
    [forget, setForget] = useState(false);
  useEffect(() => {
    let live = true;
    learning
      .detail(goal.id)
      .then((d) => {
        if (live) {
          setChecks(d.checks);
          setActive(d.checks[0]?.id ?? "");
          setError("");
        }
      })
      .catch((e) => {
        if (live) setError(e.message);
      })
      .finally(() => {
        if (live) setLoading(false);
      });
    return () => {
      live = false;
    };
  }, [goal.id, reload, learning]);
  const replace = (item: Check) => {
    setChecks((c) => [item, ...c.filter((old) => old.id !== item.id)]);
    setActive(item.id);
    refresh();
  };
  function create(mode: string) {
    const destination = lesson;
    void cmd.run(
      async (id) =>
        replace(
          await learning.create(
            id,
            goal.id,
            destination,
            mode,
            language,
            usePassage,
            model,
          ),
        ),
      JSON.stringify([goal.id, destination, mode, model, language, usePassage]),
    );
  }
  const current = checks.find((v) => v.id === active);
  const reason = {
    unchecked: "whyUnchecked",
    practice: "whyPractice",
    checking: "whyChecking",
    stable: "whyStable",
    recheck: "whyRecheck",
  } as const;
  return (
    <section className="grid gap-3">
      <div>
        <h3 className="font-semibold">{goal.title}</h3>
        <p className="text-sm text-stone-600">
          {t(goal.state)} · {t("evidence")} {goal.evidence_count}
          {goal.due_at && (
            <>
              {" "}
              · {t("due")} {new Date(goal.due_at).toLocaleDateString(language)}
            </>
          )}
        </p>
        {goal.last_result && (
          <p className="text-sm text-stone-600">
            {t(goal.last_result)} ·{" "}
            {t(goal.last_hint_used ? "assisted" : "withoutHint")}
          </p>
        )}
        <details className="mt-2 text-sm text-stone-600">
          <summary>{t("whyState")}</summary>
          <p>{t(reason[goal.state])}</p>
          {goal.last_evidence_id && (
            <button
              className="mt-1 underline"
              onClick={() => setActive(goal.last_evidence_id!)}
            >
              {t("showEvidence")}
            </button>
          )}
        </details>
      </div>
      {goal.material && (
        <label className="flex gap-2 text-sm">
          <input
            type="checkbox"
            checked={usePassage}
            onChange={(e) => setUsePassage(e.target.checked)}
          />
          {t("usePassage")}
        </label>
      )}
      <div className="flex flex-wrap gap-2">
        <button
          className={primary}
          disabled={!model || cmd.busy || loading}
          onClick={() => create("choice")}
        >
          {t("choiceCheck")}
        </button>
        <button
          className={button}
          disabled={!model || cmd.busy || loading}
          onClick={() => create("written")}
        >
          {t("writtenCheck")}
        </button>
        {usePassage && goal.material && (
          <button
            className={button}
            disabled={cmd.busy || loading}
            onClick={() => create("recall")}
          >
            {t("recallCheck")}
          </button>
        )}
      </div>
      <StudyStatus busy={loading || cmd.busy} error={cmd.error || error} />
      {error && (
        <button className={button} onClick={() => setReload((v) => v + 1)}>
          {t("retry")}
        </button>
      )}
      {checks.length > 1 && (
        <label className={label}>
          {t("record")}
          <select
            className={field}
            value={active}
            onChange={(e) => setActive(e.target.value)}
          >
            {checks.map((c) => (
              <option key={c.id} value={c.id}>
                {c.result ? t(c.result) : t("unfinished")} ·{" "}
                {c.question.slice(0, 80)}
              </option>
            ))}
          </select>
        </label>
      )}
      {current && (
        <AnswerCard key={current.id} item={current} update={replace} />
      )}
      {current && (
        <details className="text-sm">
          <summary>{t("forgetAnswer")}</summary>
          <button
            className={button}
            disabled={cmd.busy}
            onClick={() =>
              void cmd.run(async () => {
                await learning.forgetCheck(current.id);
                setReload((i) => i + 1);
                refresh();
              })
            }
          >
            {t("confirmForgetAnswer")}
          </button>
        </details>
      )}
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {forget ? (
          <>
            <span>{t("forgetExplanation")}</span>
            <button
              className={button}
              disabled={cmd.busy}
              onClick={() =>
                void cmd.run(async () => {
                  await learning.forget(goal.id);
                  onForget();
                  refresh();
                })
              }
            >
              {t("confirmForget")}
            </button>
            <button className={button} onClick={() => setForget(false)}>
              {t("cancel")}
            </button>
          </>
        ) : (
          <button
            className="text-stone-500 underline"
            onClick={() => setForget(true)}
          >
            {t("forgetGoal")}
          </button>
        )}
      </div>
    </section>
  );
}
