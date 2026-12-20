"use client";
import { useState } from "react";
import type { AssessmentPoint, StudyDeadline } from "../../lib/learner-api";
import {
  button,
  field,
  primary,
  StudyStatus,
  useCommand,
  useLearning,
  useStudyText,
} from "./common";

export const points = {
  whole: "pointWhole",
  concept: "pointConcept",
  interpretation: "pointMeaning",
  units: "pointUnits",
  direction: "pointDirection",
  calculation: "pointCalculation",
  diagnose: "pointUnknown",
} as const;

export function PointPicker({
  value,
  change,
}: {
  value: AssessmentPoint;
  change: (next: AssessmentPoint) => void;
}) {
  const t = useStudyText();
  return (
    <label className="grid gap-1 text-sm">
      {t("ratingPoint")}
      <select
        className={field + " min-w-0"}
        value={value}
        onChange={(e) => change(e.target.value as AssessmentPoint)}
      >
        {Object.entries(points).map(([key, label]) => (
          <option key={key} value={key}>
            {t(label)}
          </option>
        ))}
      </select>
    </label>
  );
}

export function DeadlineCard({
  item,
  version,
  refresh,
}: {
  item: StudyDeadline;
  version: number;
  refresh: () => Promise<void>;
}) {
  const t = useStudyText(),
    api = useLearning(),
    cmd = useCommand();
  const [content, setContent] = useState(item.content);
  const [end, setEnd] = useState(item.last_day);
  const act = (action: "accept" | "dismiss") =>
    void cmd.run(async () => {
      await api.decideDeadline(
        item.id,
        version,
        action,
        action === "accept" ? content.trim() : undefined,
        action === "accept" ? end : undefined,
      );
      await refresh();
    });
  return (
    <fieldset
      disabled={cmd.busy}
      className="grid gap-2 rounded-lg border border-stone-200 p-3 text-sm dark:border-stone-700"
    >
      <legend className="px-1 font-medium">
        {t(item.kind === "budget" ? "memoryBudget" : "memoryGoal")}
      </legend>
      <label className="grid gap-1">
        {t("limitText")}
        <input
          className={field + " min-w-0"}
          value={content}
          onChange={(e) => setContent(e.target.value)}
          maxLength={180}
        />
      </label>
      <label className="grid gap-1">
        {t("memoryEnd")}
        <input
          className={field + " min-w-0 max-w-full"}
          type="date"
          value={end}
          onChange={(e) => setEnd(e.target.value)}
        />
      </label>
      <div className="text-xs">{item.zone}</div>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className={primary}
          disabled={!end || !content.trim()}
          onClick={() => act("accept")}
        >
          {t("limitAccept")}
        </button>
        <button type="button" className={button} onClick={() => act("dismiss")}>
          {t("limitIgnore")}
        </button>
      </div>
      <StudyStatus busy={cmd.busy} error={cmd.error} />
    </fieldset>
  );
}
