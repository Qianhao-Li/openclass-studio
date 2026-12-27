const labels = {
  "review": "Premise changed or unavailable. Recheck this conclusion.",
  "jump": "Go to passage",
  "correction": "Go to correction",
  "absent": "This passage is outside the displayed conversation.",
  "basis": "Course references",
  "relation": "Use this reference as",
  "quotes": "Quotation",
  "uses": "Premise",
  "replaces": "Replaces",
  "recalled": "Retrieved passage",
  "missing": "Original version unavailable",
  "current": "Current board version",
  "historical": "Earlier board version",
  "outside": "From another learning path"
} as const;
import { useState } from "react";
import type { SelectionRef } from "../../types";

type Relation = "quotes" | "uses" | "replaces" | "recalled";
type Source = {
  node_id: string;
  relation: Relation;
  label?: string | null;
  available: boolean;
  branch?: string | null;
  current_board?: boolean | null;
  on_path: boolean;
  part?: string;
  review_reason?: string;
  correction_id?: string | null;
};

function useLabels() {
  return (key: keyof typeof labels) => labels[key];
}

export function courseSources(value: unknown): Source[] {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is Source => !!item && typeof item === "object"
    && typeof item.node_id === "string" && typeof item.available === "boolean"
    && ["quotes", "uses", "replaces", "recalled"].includes(item.relation)
    && (item.label == null || typeof item.label === "string")
    && (item.branch == null || typeof item.branch === "string"));
}

export function ReferenceRole({ selection, onChange }: {
  selection: SelectionRef;
  onChange: (value: NonNullable<SelectionRef["course_relation"]>) => void;
}) {
  const t = useLabels();
  if (selection.kind !== "chat" || !(selection.source_commit_id || selection.segment_id)) return null;
  return <select aria-label={t("relation")} title={t("relation")} value={selection.course_relation ?? "quotes"}
    className="max-w-28 shrink-0 rounded-md border border-gray-200 bg-white px-1 py-1 text-xs text-gray-700"
    onChange={event => onChange(event.target.value as NonNullable<SelectionRef["course_relation"]>)}>
    {(["quotes", "uses", "replaces"] as const).map(role => <option key={role} value={role}>{t(role)}</option>)}
  </select>;
}

export function CourseSources({ sources, locate }: {
  sources: Source[];
  locate?: (node: string, question: boolean) => boolean;
}) {
  const t = useLabels();
  const [missing, setMissing] = useState(false);
  if (!sources.length) return null;
  const review = sources.some(source => source.review_reason);
  return <details className="rounded-xl border border-gray-200 px-3 py-2 text-xs text-gray-700 dark:border-gray-700 dark:text-gray-200">
    <summary className="cursor-pointer font-medium">
      {t("basis")} ({sources.length})
      {review && <span className="ml-2 text-amber-800 dark:text-amber-300">{t("review")}</span>}
    </summary>
    {missing && <p role="status" className="mt-1">{t("absent")}</p>}
    <ul className="mt-2 space-y-2">
      {sources.map((s, i) => <li key={s.node_id + i} className="break-words">
        <strong>{t(s.relation)}</strong>{" · "}{s.available ? s.label || s.node_id : t("missing")}
        {s.available && <div className="mt-0.5 text-gray-500">
          {[s.branch, s.current_board == null ? null : t(s.current_board ? "current" : "historical"),
            s.on_path ? null : t("outside")].filter(Boolean).join(" · ")}
        </div>}
        {locate && s.available && s.on_path && s.part !== "document" && (
          <button type="button" className="mr-3 min-h-8 text-blue-700 underline dark:text-blue-300"
            onClick={() => setMissing(!locate(s.node_id, s.part === "question"))}>{t("jump")}</button>
        )}
        {locate && s.correction_id && (
          <button type="button" className="min-h-8 text-blue-700 underline dark:text-blue-300"
            onClick={() => setMissing(!locate(s.correction_id!, false))}>{t("correction")}</button>
        )}
      </li>)}
    </ul>
  </details>;
}
