"use client";

import { useInterfaceLanguage } from "../../contexts/interface-language-context";
import { useState } from "react";
import type { AIModelSelection } from "../../types";
import { PointPicker, points } from "./memory-controls";
import type {
  AssessmentPoint,
  MemoryView,
  SkillView,
  WorkRegion,
} from "../../lib/learner-api";
import {
  button,
  field,
  primary,
  StudyStatus,
  useCommand,
  useLearning,
  useStudyText,
} from "./common";

type Props = {
  view: MemoryView;
  lesson?: string;
  model?: AIModelSelection | null;
  refresh: () => Promise<void>;
};
type Lang = "zh" | "en" | "fr";
const itemStyle = "grid min-w-0 gap-2 text-sm";
const inputStyle = field + " min-w-0 max-w-full";

export function SuggestedStyle({
  item,
  version,
  refresh,
}: {
  item: NonNullable<MemoryView["suggestions"]>[number];
  version: number;
  refresh: Props["refresh"];
}) {
  const t = useStudyText(),
    api = useLearning(),
    cmd = useCommand();
  const [topic, setTopic] = useState(item.topic);
  const decide = (action: "accept" | "dismiss") =>
    void cmd.run(async () => {
      await api.decideSuggestion(
        item.id,
        action,
        version,
        topic,
        t("rememberExamples"),
      );
      await refresh();
    });
  return (
    <div
      className={
        itemStyle +
        " rounded-lg border border-stone-200 p-3 dark:border-stone-700"
      }
    >
      <p>{t("exampleAsk")}</p>
      <label>
        {t("memoryTopic")}
        <input
          className={inputStyle}
          maxLength={80}
          value={topic}
          onChange={(e) => setTopic(e.target.value)}
        />
      </label>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className={primary}
          disabled={cmd.busy}
          onClick={() => decide("accept")}
        >
          {t("rememberExamples")}
        </button>
        <button
          type="button"
          className={button}
          disabled={cmd.busy}
          onClick={() => decide("dismiss")}
        >
          {t("skipSuggestion")}
        </button>
      </div>
      <StudyStatus busy={cmd.busy} error={cmd.error} />
    </div>
  );
}

function SkillPicker({
  data,
  language,
  value,
  change,
}: {
  data: SkillView;
  language: Lang;
  value: string;
  change: (id: string) => void;
}) {
  const t = useStudyText();
  return (
    <label className={itemStyle}>
      {t("skillTarget")}
      <select
        className={inputStyle}
        value={value}
        onChange={(e) => change(e.target.value)}
      >
        <option value="">{t("unlinked")}</option>
        {data.skills.map((s) => (
          <option key={s.id} value={s.id}>
            {s.names[language]}
          </option>
        ))}
      </select>
    </label>
  );
}

function LinkAttempt({
  data,
  language,
  reload,
}: {
  data: SkillView;
  language: Lang;
  reload: () => Promise<void>;
}) {
  const t = useStudyText(),
    api = useLearning(),
    cmd = useCommand();
  const [chosen, pick] = useState(""),
    [skill, setSkill] = useState(""),
    [criterion, setCriterion] = useState<AssessmentPoint>("whole"),
    [family, setFamily] = useState(""),
    [saved, mark] = useState(false);
  const record = data.checks.find((c) => c.id === chosen);
  return (
    <div className={itemStyle}>
      <h4 className="font-semibold">{t("linkAttempt")}</h4>
      <p className="text-xs">
        {t("linkHelp")} {t("pendingCourseOnly")}
      </p>
      <label className={itemStyle}>
        {t("pickAnswer")}
        <select
          className={inputStyle}
          value={chosen}
          onChange={(e) => {
            pick(e.target.value);
            setSkill(
              data.checks.find((c) => c.id === e.target.value)?.skill ?? "",
            );
            setCriterion(
              data.checks.find((c) => c.id === e.target.value)?.criterion ??
                "whole",
            );
            setFamily("");
            mark(false);
          }}
        >
          <option value="">{t("chooseOne")}</option>
          {data.checks.map((c) => (
            <option key={c.id} value={c.id}>
              {c.question}
            </option>
          ))}
        </select>
      </label>
      {record && (
        <>
          <p>{record.question}</p>
          <SkillPicker
            data={data}
            language={language}
            value={skill}
            change={(v) => {
              setSkill(v);
              mark(false);
            }}
          />
          {skill && (
            <PointPicker
              value={criterion}
              change={(v) => {
                setCriterion(v);
                mark(false);
              }}
            />
          )}
          {skill && (
            <label>
              {t("itemFamily")}
              <input
                className={inputStyle}
                maxLength={120}
                value={family}
                onChange={(e) => {
                  setFamily(e.target.value);
                  mark(false);
                }}
              />
            </label>
          )}
          <button
            className={primary}
            type="button"
            disabled={cmd.busy}
            onClick={() =>
              void cmd.run(async () => {
                await api.linkSkill(record, skill, family, criterion);
                await reload();
                mark(true);
              })
            }
          >
            {t("memorySave")}
          </button>
          {saved && <p role="status">{t("memoryUpdated")}</p>}
        </>
      )}
      <StudyStatus busy={cmd.busy} error={cmd.error} />
    </div>
  );
}

function Handwriting({
  lesson,
  model,
  data,
  language,
  view,
  reload,
}: {
  lesson: string;
  model: AIModelSelection;
  data: SkillView;
  language: Lang;
  view: MemoryView;
  reload: () => Promise<void>;
}) {
  const api = useLearning(),
    cmd = useCommand(),
    t = useStudyText();
  const [images, setImages] = useState<{ id: string; name: string }[] | null>(
    null,
  );
  const [photo, setPhoto] = useState<{
    id: string;
    preview: string;
    fingerprint: string;
  } | null>(null);
  const [purpose, setPurpose] = useState<WorkRegion["purpose"]>("unknown");
  const [criterion, setCriterion] = useState<AssessmentPoint>("whole");
  const [attach, setAttach] = useState("");
  const [coords, setCoords] = useState([5, 30, 90, 25]);
  const [text, setText] = useState(""),
    [question, setQuestion] = useState(""),
    [skill, setSkill] = useState("");
  const choices = data.checks.filter(
    (c) =>
      c.lesson_id === lesson &&
      c.skill === skill &&
      (c.criterion ?? "whole") === criterion,
  );
  const attempt = choices.find((c) => c.id === attach);
  const [confirmed, confirmText] = useState(false),
    [retain, setRetain] = useState(false);
  const [notice, setNotice] = useState("");
  const [x, y, w, h] = coords;
  const region = photo
    ? {
        source_id: photo.id,
        lesson_id: lesson,
        model,
        purpose,
        fingerprint: photo.fingerprint,
        bounds: coords,
      }
    : null;
  function clear() {
    setAttach("");
    confirmText(false);
    setRetain(false);
    setText("");
    setNotice("");
  }
  return (
    <div className={itemStyle}>
      <button
        type="button"
        disabled={cmd.busy}
        className={button}
        aria-expanded={!!images}
        onClick={() =>
          void cmd.run(async () => {
            clear();
            setPhoto(null);
            setPurpose("unknown");
            setImages(images ? null : await api.images(lesson));
          })
        }
      >
        {t("handwriting")}
      </button>
      {images && (
        <>
          <p className="text-xs">{t("imageHelp")}</p>
          {!images.length ? (
            <p>{t("noImages")}</p>
          ) : (
            <label className={itemStyle}>
              {t("selectImage")}
              <select
                className={inputStyle}
                disabled={cmd.busy}
                value={photo?.id ?? ""}
                onChange={(e) => {
                  const id = e.target.value;
                  clear();
                  setPhoto(null);
                  setPurpose("unknown");
                  setQuestion("");
                  setSkill("");
                  if (id)
                    void cmd.run(async () =>
                      setPhoto({ id, ...(await api.image(lesson, id)) }),
                    );
                }}
              >
                <option value="">{t("chooseOne")}</option>
                {images.map((im) => (
                  <option key={im.id} value={im.id}>
                    {im.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {photo && region && (
            <fieldset disabled={cmd.busy} className={itemStyle}>
              <label className={itemStyle}>
                {t("ownership")}
                <select
                  value={purpose}
                  className={inputStyle}
                  onChange={(e) => {
                    const next = e.target.value as WorkRegion["purpose"];
                    const saved = view.media?.some(
                      (m) =>
                        m.lesson_id === lesson &&
                        m.source_id === photo.id &&
                        m.source_hash === photo.fingerprint &&
                        JSON.stringify(JSON.parse(m.region)) ===
                          JSON.stringify(coords),
                    );
                    if (next !== "own" && purpose === "own" && saved) {
                      if (!window.confirm(t("undoOwnership"))) return;
                      void cmd.run(async () => {
                        await api.changePurpose(
                          { ...region, purpose: next },
                          view.settings.version,
                        );
                        clear();
                        setPurpose(next);
                        await reload();
                      });
                    } else {
                      clear();
                      setPurpose(next);
                    }
                  }}
                >
                  <option value="unknown">{t("uncertainOwner")}</option>
                  <option value="textbook">{t("textbookMaterial")}</option>
                  <option value="peer">{t("someoneElse")}</option>
                  <option value="own">{t("ownWork")}</option>
                </select>
              </label>
              {purpose !== "own" ? (
                <p className="text-xs">{t("materialOnly")}</p>
              ) : (
                <>
                  <p className="text-xs">{t("cropHelp")}</p>
                  <div className="relative overflow-hidden rounded border bg-white">
                    {/* The preview is a private data URL, never sent through an image proxy. */}
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      alt={t("selectImage")}
                      src={photo.preview}
                      className="block h-auto w-full"
                    />
                    <div
                      className="pointer-events-none absolute border-2 border-sky-600"
                      style={{
                        left: x + "%",
                        top: y + "%",
                        width: w + "%",
                        height: h + "%",
                        boxShadow: "0 0 0 100vmax #0008",
                      }}
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    {[
                      t("leftEdge"),
                      t("topEdge"),
                      t("regionWidth"),
                      t("regionHeight"),
                    ].map((title, i) => (
                      <label key={title} className="grid min-w-0 text-xs">
                        {title} {coords[i]}%
                        <input
                          type="range"
                          className="w-full"
                          min={i < 2 ? 0 : 1}
                          max={[100 - w, 100 - h, 100 - x, 100 - y][i]}
                          value={coords[i]}
                          onChange={(e) => {
                            clear();
                            setCoords(
                              coords.map((v, j) =>
                                i === j ? Number(e.target.value) : v,
                              ),
                            );
                          }}
                        />
                      </label>
                    ))}
                  </div>
                  <p className="text-xs">{t("visionCost")}</p>
                  <button
                    type="button"
                    disabled={w * h === 10000}
                    className={button}
                    onClick={() =>
                      void cmd.run(async () => {
                        clear();
                        const read = await api.readStep(region);
                        setText(read.transcription);
                        setNotice(
                          t(read.certain ? "verifyText" : "unclearText"),
                        );
                      })
                    }
                  >
                    {t("readRegion")}
                  </button>
                  <label className={itemStyle}>
                    {t("exerciseText")}
                    <textarea
                      className={inputStyle}
                      rows={2}
                      maxLength={800}
                      value={question}
                      onChange={(e) => {
                        setQuestion(e.target.value);
                        confirmText(false);
                      }}
                    />
                  </label>
                  <label className={itemStyle}>
                    {t("stepText")}
                    <textarea
                      className={inputStyle}
                      rows={2}
                      maxLength={600}
                      value={text}
                      onChange={(e) => {
                        setText(e.target.value);
                        confirmText(false);
                      }}
                    />
                  </label>
                  <SkillPicker
                    data={data}
                    language={language}
                    value={skill}
                    change={(s) => {
                      setSkill(s);
                      setAttach("");
                      confirmText(false);
                    }}
                  />
                  {skill && (
                    <PointPicker
                      value={criterion}
                      change={(v) => {
                        setCriterion(v);
                        setAttach("");
                        confirmText(false);
                      }}
                    />
                  )}
                  <label className="text-xs">
                    <input
                      type="checkbox"
                      checked={confirmed}
                      onChange={(e) => confirmText(e.target.checked)}
                    />{" "}
                    {t("confirmRegion")}
                  </label>
                  {view.settings.collect && !view.settings.paused && (
                    <label className="text-xs">
                      <input
                        type="checkbox"
                        checked={retain}
                        onChange={(e) => setRetain(e.target.checked)}
                      />{" "}
                      {t("retainStep")}
                    </label>
                  )}
                  {retain && skill && (
                    <label className={itemStyle}>
                      {t("supplementTo")}
                      <select
                        className={inputStyle}
                        value={attach}
                        onChange={(e) => setAttach(e.target.value)}
                      >
                        <option value="">{t("newAttempt")}</option>
                        {choices.map((c, i) => (
                          <option key={c.id} value={c.id}>
                            {i + 1}. {c.question}
                          </option>
                        ))}
                        <option value="retry">{t("separateRetry")}</option>
                      </select>
                      <span className="text-xs">{t("linkStepHelp")}</span>
                    </label>
                  )}
                  <button
                    type="button"
                    className={primary}
                    disabled={
                      (retain && !!attach && attach !== "retry" && !attempt) ||
                      !confirmed ||
                      !skill ||
                      !question.trim() ||
                      !text.trim() ||
                      w * h === 10000
                    }
                    onClick={() =>
                      void cmd.run(async (attemptId) => {
                        const result = await api.reviewStep(region, {
                          criterion,
                          attempt_id: retain ? attempt?.id : undefined,
                          attempt_version: retain
                            ? attempt?.version
                            : undefined,
                          new_attempt:
                            retain && attach === "retry"
                              ? attemptId
                              : undefined,
                          confirmed,
                          retain:
                            retain &&
                            view.settings.collect &&
                            !view.settings.paused,
                          transcription: text,
                          question,
                          skill,
                          expected_version: view.settings.version,
                          language,
                        });
                        setNotice(
                          result.feedback +
                            " " +
                            t(
                              result.disputed
                                ? "disputedStep"
                                : result.supplement
                                  ? "joinedStep"
                                  : result.retained
                                    ? "stepRetained"
                                    : "stepPrivate",
                            ),
                        );
                        setRetain(false);
                        setAttach("");
                        confirmText(false);
                        await reload();
                      })
                    }
                  >
                    {t("reviewStep")}
                  </button>
                  {notice && (
                    <p role="status" className="whitespace-pre-wrap">
                      {notice}
                    </p>
                  )}
                </>
              )}
            </fieldset>
          )}
        </>
      )}
      <StudyStatus busy={cmd.busy} error={cmd.error} />
    </div>
  );
}

export function ProgressPanel({ lesson, model, view, refresh }: Props) {
  const api = useLearning(),
    cmd = useCommand(),
    t = useStudyText(),
    locale = useInterfaceLanguage().language;
  const lang = locale.startsWith("zh")
    ? "zh"
    : locale.startsWith("fr")
      ? "fr"
      : "en";
  const [data, setData] = useState<SkillView | null>(null);
  const [all, showAll] = useState(false);
  async function reload() {
    setData(await api.skills());
    await refresh();
  }
  const displayed =
    data?.skills.filter((x) => all || x.evidence > 0 || !!x.criteria?.length) ??
    [];
  return (
    <section className={itemStyle}>
      <button
        type="button"
        className={button}
        disabled={cmd.busy}
        aria-expanded={!!data}
        onClick={() =>
          void cmd.run(async () => setData(data ? null : await api.skills()))
        }
      >
        {t("skillProgress")}
      </button>
      <StudyStatus busy={cmd.busy} error={cmd.error} />
      {data && (
        <>
          <p className="text-xs">{t("skillHelp")}</p>
          <label className="text-xs">
            <input
              type="checkbox"
              checked={all}
              onChange={(e) => showAll(e.target.checked)}
            />{" "}
            {t("showUnmeasured")}
          </label>
          {displayed.length ? (
            <ul className="divide-y divide-stone-200 dark:divide-stone-700">
              {displayed.map((s) => (
                <li key={s.id} className="py-2">
                  <div className="flex flex-wrap justify-between gap-1">
                    <strong>{s.names[lang]}</strong>
                    <span>{t(s.state)}</span>
                  </div>
                  <p className="text-xs">
                    {!!s.criteria?.length && (
                      <strong>{t("pointWhole")}　</strong>
                    )}
                    {t("attemptCount")} {s.evidence}　{t("independentCount")}{" "}
                    {s.days}
                  </p>
                  {s.criteria?.map((c) => (
                    <p key={c.criterion} className="text-xs">
                      {t(points[c.criterion])}　{t(c.state)}　
                      {t("attemptCount")} {c.evidence_count}
                    </p>
                  ))}
                  {!!s.requires.length && (
                    <p className="text-xs">
                      {t("requiresSkill")}{" "}
                      {s.requires
                        .map(
                          (k) =>
                            data.skills.find((v) => v.id === k)?.names[lang],
                        )
                        .join(", ")}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <p>{t("noSkillYet")}</p>
          )}
          {!!data.checks.length && (
            <LinkAttempt data={data} language={lang} reload={reload} />
          )}
          {lesson && model && (
            <Handwriting
              lesson={lesson}
              model={model}
              language={lang}
              data={data}
              view={view}
              reload={reload}
            />
          )}
          {view.media?.map((m) => (
            <div
              key={m.id}
              className="flex flex-wrap items-center justify-between gap-2"
            >
              <span>
                {m.title}　{new Date(m.created_at).toLocaleDateString()}
              </span>
              {model && m.lesson_id === lesson && (
                <button
                  type="button"
                  className={button}
                  disabled={cmd.busy}
                  onClick={() => {
                    if (window.confirm(t("undoOwnership")))
                      void cmd.run(async () => {
                        await api.changePurpose(
                          {
                            lesson_id: m.lesson_id,
                            source_id: m.source_id,
                            fingerprint: m.source_hash,
                            bounds: JSON.parse(m.region),
                            model,
                            purpose: "textbook",
                          },
                          view.settings.version,
                        );
                        await reload();
                      });
                  }}
                >
                  {t("markMaterial")}
                </button>
              )}
              <button
                type="button"
                className={button}
                disabled={cmd.busy}
                onClick={() =>
                  void cmd.run(async () => {
                    await api.withdrawStep(m.id);
                    await reload();
                  })
                }
              >
                {t("withdrawStep")}
              </button>
            </div>
          ))}
        </>
      )}
    </section>
  );
}
