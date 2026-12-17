import { request } from "./api";
import type { AIModelSelection } from "../types";

export type MaterialRef = { lesson_id: string; key: string; digest: string };
export type Material = {
  material: MaterialRef;
  title: string;
  lesson_title: string;
  kind: string;
};
export type Score = "correct" | "incorrect" | "partial" | "pending" | "void";
export type Goal = {
  last_result?: "correct" | "partial" | "incorrect" | null;
  last_hint_used?: boolean;
  id: string;
  lesson_id: string;
  title: string;
  material: MaterialRef | null;
  state: "unchecked" | "checking" | "practice" | "stable" | "recheck";
  evidence_count: number;
  last_evidence_id: string | null;
  independent_days: number;
  due_at: string | null;
  due: boolean;
};
export type Check = {
  id: string;
  lesson_id: string;
  question: string;
  choices: string[];
  has_hint: boolean;
  hint: string | null;
  result: Score | null;
  answer?: string;
  answered_at: string | null;
  feedback?: string;
  method?: "key" | "rubric" | "self" | "step" | "repeat";
  reference?: string;
  version: number;
  mode: string;
  created_at: string;
};
export type Preferences = {
  personalize: boolean;
  teaching_preference: string;
  daily_limit: number;
  timezone: string;
  version: number;
};
export type Overview = {
  recent_goal_id?: string | null;
  goals: Goal[];
  due_ids: string[];
  due_total: number;
  preferences: Preferences;
  keeping: boolean;
  plan: { id: string; title: string; goals: string[] } | null;
};
export type Hit = {
  id: string;
  title: string;
  excerpt: string;
  date: string;
  kind: "goal" | "attempt" | "conversation" | "section";
  lesson_id: string;
  material?: MaterialRef;
  goal_id?: string;
};
type Results = {
  semantic_limited: boolean;
  unavailable_courses: number;
  hits: Hit[];
  next_course_offset: number | null;
  semantic: boolean;
};
export type MemoryKind =
  "preference" | "goal" | "background" | "difficulty" | "budget";
export type AssessmentPoint =
  | "whole"
  | "units"
  | "interpretation"
  | "concept"
  | "direction"
  | "calculation"
  | "diagnose";
export type StudyDeadline = {
  id: string;
  content: string;
  kind: "budget" | "goal";
  topic: string;
  zone: string;
  last_day: string;
  minutes: number | null;
};
export type SkillView = {
  catalog: string;
  skills: {
    id: string;
    names: Record<"zh" | "en" | "fr", string>;
    state: Goal["state"];
    evidence: number;
    days: number;
    requires: string[];
    criteria?: {
      criterion: AssessmentPoint;
      state: Goal["state"];
      evidence_count: number;
      independent_days: number;
    }[];
  }[];
  checks: {
    id: string;
    skill: string;
    criterion?: AssessmentPoint;
    lesson_id?: string;
    version: number;
    fingerprint: string;
    question: string;
  }[];
};
export type WorkRegion = {
  lesson_id: string;
  source_id: string;
  fingerprint: string;
  bounds: number[];
  purpose: "own" | "peer" | "unknown" | "textbook";
  model: AIModelSelection;
};
export type MemoryNote = {
  id: string;
  kind: MemoryKind;
  topic: string;
  content: string;
  recorded_at: string;
  expires_at: number | null;
  version: number;
  lesson_id: string;
  used: boolean;
  can_undo?: boolean;
};
export type MemorySettings = {
  transfer?: boolean;
  enabled: boolean;
  collect: boolean;
  version: number;
  paused: boolean;
};
export type MemoryView = {
  proposals?: StudyDeadline[];
  suggestions?: { id: string; topic: string; count: number }[];
  media?: {
    id: string;
    title: string;
    created_at: string;
    lesson_id: string;
    check_id: string;
    version: number;
    source_id: string;
    source_hash: string;
    region: string;
  }[];
  settings: MemorySettings;
  notes: MemoryNote[];
  preferences: Preferences;
  used_preference: boolean;
  used_checks: Pick<Goal, "title">[];
};
export type MemoryPreview = {
  messages: string[];
  token: string;
  offset: number;
  more: boolean;
};
export function learningApi(session?: string) {
  const root =
    (session
      ? "/api/learning-sessions/" + encodeURIComponent(session) + "/studio"
      : "") + "/api/learner";
  const send = <T>(path: string, data: unknown, method = "POST") =>
    request<T>(root + path, { method, body: JSON.stringify(data) });
  return {
    memory: (lesson?: string) =>
      request<MemoryView>(
        root +
          "/memory" +
          (lesson ? "?lesson_id=" + encodeURIComponent(lesson) : ""),
      ),
    memorySettings: (s: MemorySettings, lesson_id?: string) =>
      send<MemorySettings>(
        "/memory/settings",
        {
          enabled: s.enabled,
          collect: s.collect,
          transfer: s.transfer,
          expected_version: s.version,
          lesson_id,
          paused: lesson_id ? s.paused : undefined,
        },
        "PUT",
      ),
    remember: (
      note: Pick<MemoryNote, "content" | "topic" | "kind" | "expires_at">,
      old?: MemoryNote,
    ) =>
      send(
        "/memory/notes" + (old ? "/" + encodeURIComponent(old.id) : ""),
        { ...note, expected_version: old?.version ?? 0 },
        old ? "PUT" : "POST",
      ),
    undoMemory: (note: MemoryNote) =>
      send(
        "/memory/notes/" +
          encodeURIComponent(note.id) +
          "/undo?version=" +
          note.version,
        {},
      ),
    decideSuggestion: (
      key: string,
      action: "accept" | "dismiss",
      version: number,
      topic: string,
      content: string,
    ) =>
      send("/memory/suggestions/" + encodeURIComponent(key) + "/decision", {
        action,
        expected_version: version,
        topic,
        content,
      }),
    decideDeadline: (
      key: string,
      expected_version: number,
      action: "accept" | "dismiss",
      content?: string,
      last_day?: string,
    ) =>
      send("/memory/deadlines/" + encodeURIComponent(key), {
        expected_version,
        action,
        content,
        last_day,
      }),
    changePurpose: (area: WorkRegion, expected_version: number) =>
      send("/memory/media-purpose", { ...area, expected_version }),
    skills: () => request<SkillView>(root + "/memory/skills"),
    linkSkill: (
      record: SkillView["checks"][number],
      skill: string,
      family: string,
      criterion: AssessmentPoint = "whole",
    ) =>
      send(
        "/memory/skills/" + encodeURIComponent(record.id),
        {
          skill,
          family,
          criterion,
          version: record.version,
          fingerprint: record.fingerprint,
        },
        "PUT",
      ),
    images: (lesson: string) =>
      request<{ id: string; name: string }[]>(
        root + "/memory/images?lesson_id=" + encodeURIComponent(lesson),
      ),
    image: (lesson: string, id: string) =>
      request<{ preview: string; fingerprint: string }>(
        root +
          "/memory/images/" +
          encodeURIComponent(id) +
          "?lesson_id=" +
          encodeURIComponent(lesson),
      ),
    readStep: (area: WorkRegion) =>
      send<{ transcription: string; certain: boolean }>(
        "/memory/media/read",
        area,
      ),
    reviewStep: (
      area: WorkRegion,
      data: {
        question: string;
        transcription: string;
        skill: string;
        confirmed: boolean;
        retain: boolean;
        attempt_id?: string;
        attempt_version?: number;
        new_attempt?: string;
        criterion?: AssessmentPoint;
        expected_version: number;
        language: string;
      },
    ) =>
      send<{
        feedback: string;
        certain: boolean;
        retained: boolean;
        disputed?: boolean;
        supplement?: boolean;
      }>("/memory/media-grants", { ...area, ...data }),
    withdrawStep: (key: string) =>
      request(root + "/memory/media-grants/" + encodeURIComponent(key), {
        method: "DELETE",
      }),
    forgetMemory: (note: MemoryNote) =>
      request(
        root +
          "/memory/notes/" +
          encodeURIComponent(note.id) +
          "?version=" +
          note.version,
        { method: "DELETE" },
      ),
    memoryPreview: (lesson: string, offset: number) =>
      request<MemoryPreview>(
        root +
          "/memory/history?lesson_id=" +
          encodeURIComponent(lesson) +
          "&offset=" +
          offset,
      ),
    importMemory: (
      lesson_id: string,
      model: AIModelSelection,
      preview: MemoryPreview,
      request_id: string,
    ) =>
      send<{ added: number }>("/memory/history", {
        lesson_id,
        model,
        request_id,
        offset: preview.offset,
        token: preview.token,
      }),
    reviewHere: (lesson: string) =>
      send<{ goals: string[] }>(
        "/lessons/" + encodeURIComponent(lesson) + "/review-here",
        {},
      ),
    keep: () => send<{ keeping: boolean }>("/keep", {}),
    suggest: (
      request: string,
      language: string,
      text_model?: AIModelSelection | null,
    ) =>
      send<{
        goals: {
          id: string;
          evidence_date: string | null;
          lesson_match_only?: boolean;
          state: Goal["state"];
          title: string;
        }[];
        filters: { since: string | null; until: string | null } | null;
      }>("/review-suggestions", { request, language, text_model }),
    overview: (lesson?: string) =>
      request<Overview>(
        root +
          "/overview" +
          (lesson ? "?lesson_id=" + encodeURIComponent(lesson) : ""),
      ),
    materials: (id: string) =>
      request<Material[]>(
        root + "/lessons/" + encodeURIComponent(id) + "/materials",
      ),
    detail: (id: string) =>
      request<{ goal: Goal; checks: Check[] }>(
        root + "/goals/" + encodeURIComponent(id),
      ),
    add: (
      request_id: string,
      lesson_id: string,
      title: string,
      material?: MaterialRef,
    ) =>
      send<Goal>(
        "/goals?timezone=" +
          encodeURIComponent(
            Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
          ),
        { request_id, lesson_id, title, material },
      ),
    forget: (id: string) =>
      request(root + "/goals/" + encodeURIComponent(id), { method: "DELETE" }),
    forgetCheck: (id: string) =>
      request(root + "/checks/" + encodeURIComponent(id), { method: "DELETE" }),
    create: (
      request_id: string,
      goal_id: string,
      lesson_id: string | undefined,
      mode: string,
      language: string,
      use_material: boolean,
      text_model?: AIModelSelection | null,
    ) =>
      send<Check>("/checks", {
        request_id,
        goal_id,
        lesson_id,
        mode,
        language,
        use_material,
        text_model,
      }),
    hint: (id: string) =>
      send<Check>("/checks/" + encodeURIComponent(id) + "/hint", {}),
    answer: (id: string, answer: string) =>
      send<Check>("/checks/" + encodeURIComponent(id) + "/answers", { answer }),
    correct: (
      id: string,
      expected_version: number,
      result: Score,
      reason: string,
    ) =>
      send<Check>(
        "/checks/" + encodeURIComponent(id) + "/assessment",
        { expected_version, result, reason },
        "PUT",
      ),
    plan: (request_id: string, title: string, goals: string[]) =>
      send<{ lesson_id: string }>("/review-courses", {
        request_id,
        title,
        goals,
      }),
    search: (
      query: string,
      since: string,
      until: string,
      include_courses: boolean,
      course_offset: number,
    ) =>
      send<Results>("/search", {
        query,
        since: since || null,
        until: until || null,
        include_courses,
        course_offset,
      }),
    prefs: (p: Preferences) =>
      send<Preferences>(
        "/preferences",
        {
          personalize: p.personalize,
          daily_limit: p.daily_limit,
          teaching_preference: p.teaching_preference,
          timezone: p.timezone,
          expected_version: p.version,
        },
        "PUT",
      ),
  };
}
