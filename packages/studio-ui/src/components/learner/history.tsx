"use client";

import { useState } from "react";
import { type Hit, type MaterialRef } from "../../lib/learner-api";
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

export function StudyHistory({
  onGoal,
  onMaterial,
}: {
  onGoal: (id: string) => void;
  onMaterial: (title: string, ref: MaterialRef) => void;
}) {
  const t = useStudyText(),
    cmd = useCommand(),
    learning = useLearning();
  const [q, setQ] = useState(""),
    [since, setSince] = useState(""),
    [until, setUntil] = useState("");
  const [courses, setCourses] = useState(true);
  const [hits, setHits] = useState<Hit[] | null>(null),
    [next, setNext] = useState<number | null>(null);
  const [limited, setLimited] = useState(false),
    [unavailable, setUnavailable] = useState(0);
  const [last, setLast] = useState(""),
    [semantic, setSemantic] = useState(false);
  const options = JSON.stringify([q, since, until, courses]);
  function search(offset: number) {
    void cmd.run(async () => {
      const data = await learning.search(q, since, until, courses, offset);
      setHits((previous) =>
        offset
          ? [
              ...new Map(
                [...(previous || []), ...data.hits].map((v) => [v.id, v]),
              ).values(),
            ]
          : data.hits,
      );
      setLimited(data.semantic_limited);
      setUnavailable(data.unavailable_courses);
      setSemantic(data.semantic);
      setNext(data.next_course_offset);
      setLast(options);
    });
  }
  return (
    <section className="grid gap-3">
      <form
        className="grid gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          search(0);
        }}
      >
        <label className={label}>
          {t("historyQuery")}
          <input
            className={field}
            value={q}
            maxLength={300}
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
        <div className="flex flex-wrap gap-2">
          <label className={label}>
            {t("from")}
            <input
              className={field}
              type="date"
              value={since}
              onChange={(e) => setSince(e.target.value)}
            />
          </label>
          <label className={label}>
            {t("to")}
            <input
              className={field}
              type="date"
              min={since}
              value={until}
              onChange={(e) => setUntil(e.target.value)}
            />
          </label>
        </div>
        <label className="flex gap-2 text-sm">
          <input
            type="checkbox"
            checked={courses}
            onChange={(e) => setCourses(e.target.checked)}
          />
          {t("includeCourses")}
        </label>
        <button className={primary} disabled={cmd.busy || !q.trim()}>
          {t("search")}
        </button>
      </form>
      <StudyStatus {...cmd} />
      {hits && (
        <p role="status" className="text-sm text-stone-600">
          {hits.length
            ? t(semantic ? "hybridResults" : "keywordResults")
            : t("noHits")}
        </p>
      )}
      {limited && <p className="text-xs">{t("limitedSearch")}</p>}
      {unavailable > 0 && (
        <p className="text-xs">
          {t("unavailableCourses")} {unavailable}
        </p>
      )}
      {hits?.map((h) => (
        <article
          key={h.id}
          className="grid gap-1 rounded-lg border p-3 text-sm"
        >
          <strong>{h.title}</strong>
          <span>
            {t(h.kind)} · {h.date && new Date(h.date).toLocaleDateString()}
          </span>
          <p className="whitespace-pre-wrap break-words">{h.excerpt}</p>
          {h.goal_id ? (
            <button className={button} onClick={() => onGoal(h.goal_id!)}>
              {t("inspect")}
            </button>
          ) : (
            h.material && (
              <button
                className={button}
                onClick={() => onMaterial(h.title, h.material!)}
              >
                {t("useMaterial")}
              </button>
            )
          )}
        </article>
      ))}
      {next !== null && last === options && (
        <button
          disabled={cmd.busy}
          className={button}
          onClick={() => search(next)}
        >
          {t("moreCourses")}
        </button>
      )}
    </section>
  );
}
