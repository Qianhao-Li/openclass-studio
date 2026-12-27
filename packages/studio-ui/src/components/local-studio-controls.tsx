"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useSearchParams } from "next/navigation";
import { LocalPlatformControls } from "./local-platform-controls";
import { LocalAccountMenu } from "./local-account-menu";
import { useRoutePanel } from "../hooks/use-route-panel";
import { ApiRequestError, api } from "../lib/api";
import { clearCourseHandoff } from "../lib/course-handoff";
import { localStudio, type DeletedLocalCourse, type DeletedLocalCourses } from "../lib/local-studio-api";
import { useInterfaceLanguage } from "../contexts/interface-language-context";
import { MODEL_CREDENTIALS_CHANGED_EVENT } from "./course-studio/model-catalog";
import type { AIProviderCredentialStatus, CoursePackage, CodexLoginStartResponse } from "../types";
import type { WorkspaceSummary } from "../types/workspace-summary";

type ControlsProps = {
  onNavigate?: (href: string) => Promise<void>;
  prepareRestore?: () => Promise<void>;
  lesson?: string;
  model?: import("../types").AIModelSelection | null;
};

export function LocalStudioControls({ onNavigate, prepareRestore, lesson, model }: ControlsProps = {}) {
  const { language, intlLocale } = useInterfaceLanguage();
  const zh = language === "zh-CN";
  const dialog = useRef<HTMLDialogElement>(null);
  const running = useRef(false);
  const [deleted, setDeleted] = useState<DeletedLocalCourses | null>(null);
  const [restoring, setRestoring] = useState("");
  const [attempt, setAttempt] = useState(0);
  const params = useSearchParams();
  const [panel, setPanel] = useRoutePanel<"files" | "deleted" | "models" | null>(params.get("files") === "1" ? "files" : null);
  const [workspace, setWorkspace] = useState<WorkspaceSummary | null>(null);
  const [providers, setProviders] = useState<AIProviderCredentialStatus[]>([]);
  const [provider, setProvider] = useState("");
  const [key, setKey] = useState("");
  const [config, setConfig] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [modelLogin, setModelLogin] = useState<CodexLoginStartResponse | null>(null);
  const [loginMessage, setLoginMessage] = useState("");
  const upload = useRef<HTMLInputElement | null>(null);
  const selected = providers.find(item => item.provider === provider);

  useEffect(() => {
    const element = dialog.current;
    if (!element || !panel) return;
    element.showModal();
    return () => element.close();
  }, [panel]);

  useEffect(() => {
    if (!panel) return;
    let disposed = false;
    async function load() {
      if (panel === "deleted") {
        const list = await localStudio.recentlyDeleted();
        if (!disposed) setDeleted(list);
      } else if (panel === "files") {
        const value = await api.getWorkspaceSummary();
        if (!disposed) setWorkspace(value);
      } else {
        const value = await api.getModelCredentials();
        if (!disposed) {
          setProviders(value);
          setProvider(current => current || value[0]?.provider || "");
        }
      }
    }
    void load().catch(cause => {
      if (!disposed) setError(cause instanceof Error ? cause.message : "Unable to load workspace");
    });
    return () => { disposed = true; };
  }, [panel, attempt]);

  function showPanel(next: typeof panel) {
    if (running.current) return;
    setError("");
    setKey("");
    setDeleted(null);
    setWorkspace(null);
    setPanel(next);
  }

  useEffect(() => {
    if (!modelLogin || panel !== "models") return;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const value = await api.getCodexLoginStatus(modelLogin!.login_id);
        if (disposed) return;
        if (value.status === "succeeded") {
          setLoginMessage("ChatGPT account connected."); setModelLogin(null);
          window.dispatchEvent(new Event(MODEL_CREDENTIALS_CHANGED_EVENT));
        } else if (value.status !== "pending") { setError(value.error || `Connection ${value.status}.`); setModelLogin(null); }
        else timer = setTimeout(poll, 2500);
      } catch (cause) { if (!disposed) setError(cause instanceof Error ? cause.message : "Unable to check account connection"); }
    }
    void poll();
    return () => { disposed = true; clearTimeout(timer); };
  }, [modelLogin, panel]);

  async function navigate(href: string) {
    if (onNavigate) await onNavigate(href); else window.location.assign(href);
  }
  async function openCourse(course: Pick<CoursePackage, "active_lesson_id">) {
    if (!course.active_lesson_id) throw new Error("This course has no active page.");
    if (course.active_lesson_id !== lesson) await navigate(`/studio?lesson=${encodeURIComponent(course.active_lesson_id)}`);
    setPanel(null);
  }
  async function run(action: () => Promise<unknown>) {
    if (running.current) return;
    running.current = true;
    setBusy(true); setError("");
    try { await action(); } catch (cause) { setError(cause instanceof Error ? cause.message : "The operation could not be completed"); }
    finally { running.current = false; setBusy(false); setRestoring(""); }
  }

  async function restore(item: DeletedLocalCourse) {
    setRestoring(item.id);
    await prepareRestore?.();
    try {
      // Use the versions shown to the reader. A changed target needs another explicit choice.
      const saved = await localStudio.restoreCourse(item);
      clearCourseHandoff();
      const destination = new URL("/studio", window.location.origin);
      if (saved.lesson_id) destination.searchParams.set("lesson", saved.lesson_id);
      else destination.searchParams.set("files", "1");
      setPanel(null);
      window.location.replace(destination.href);
    } catch (cause) {
      setDeleted(null);
      if (cause instanceof ApiRequestError && [404, 409, 410].includes(cause.status)) {
        throw new Error(zh ? "课程或删除记录已变更。请刷新列表，检查最新版本后再恢复。" :
          "The course or deletion record changed. Refresh the list and check the current version before restoring.");
      }
      throw new Error(zh ? "无法确认恢复结果。请先刷新列表并检查本机课程。" :
        "Studio could not confirm the restore. Refresh the list and check Courses on this device before trying again.");
    }
  }

  async function saveKey() {
    await api.saveModelCredential(provider, key, config);
    setKey("");
    setProviders(await api.getModelCredentials());
    window.dispatchEvent(new Event(MODEL_CREDENTIALS_CHANGED_EVENT));
  }
  return <>
    <LocalPlatformControls onNavigate={onNavigate} renderTrigger={({ onOpen, connected }) => <LocalAccountMenu
      connected={connected} lesson={lesson} model={model}
      onCourses={() => showPanel("files")}
      onModels={() => showPanel("models")}
      onPlatform={onOpen}
    />} />
    {/* The avatar container is hidden in phone reading mode. A dialog must survive a resize. */}
    {panel && typeof document !== "undefined" ? createPortal(<dialog ref={dialog} aria-modal="true"
      aria-label={panel === "files" ? (zh ? "本机课程" : "Local courses") :
        panel === "deleted" ? (zh ? "最近删除" : "Recently deleted") : "Personal models"}
      onCancel={event => { event.preventDefault(); showPanel(null); }}
      className="m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-xl overflow-y-auto rounded-2xl bg-white p-4 text-stone-900 shadow-xl backdrop:bg-black/30 sm:p-6">
        <header className="mb-5 flex items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">{panel === "files" ? (zh ? "本机课程" : "Courses on this device") :
            panel === "deleted" ? (zh ? "最近删除" : "Recently deleted") : "Your model accounts and API keys"}</h2>
          <button type="button" disabled={busy} aria-label={zh ? "关闭对话框" : "Close dialog"} className="size-9 shrink-0 rounded-lg hover:bg-stone-100 pointer-coarse:size-11" onClick={() => showPanel(null)}>✕</button>
        </header>
        {error ? <p role="alert" className="mb-4 text-sm text-red-700">{error}</p> : null}
        {panel === "deleted" ? <>
          <div className="mb-4 flex flex-wrap gap-2">
            <button type="button" disabled={busy} className="rounded-lg border px-3 py-2 text-sm" onClick={() => showPanel("files")}>
              {zh ? "返回本机课程" : "Back to courses"}
            </button>
            <button type="button" disabled={busy || (!deleted && !error)} className="rounded-lg border px-3 py-2 text-sm"
              onClick={() => { setError(""); setDeleted(null); setAttempt(value => value + 1); }}>
              {zh ? "刷新列表" : "Refresh list"}
            </button>
          </div>
          {deleted ? <>
            <p className="mb-3 text-sm text-stone-600">{zh ? `删除的课程在本机保留 ${deleted.retention_days} 天。` :
              `Deleted courses stay on this device for ${deleted.retention_days} days.`}</p>
            {deleted.items.length ? <ul className="space-y-2">
              {deleted.items.map(item => <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3">
                <div className="min-w-0 flex-1 basis-48">
                  <p className="font-medium [overflow-wrap:anywhere]">{item.title}</p>
                  <p className="mt-1 text-xs text-stone-600">{item.kind === "package" && (zh ? `共 ${item.lesson_count} 节 · ` : `${item.lesson_count} lessons · `)}
                    {zh ? "删除于 " : "Deleted "}<time dateTime={item.deleted_at}>{new Date(item.deleted_at).toLocaleString(intlLocale)}</time>
                  </p>
                  <p className="text-xs text-stone-600">{zh ? "保留至 " : "Available until "}<time dateTime={item.expires_at}>{new Date(item.expires_at).toLocaleString(intlLocale)}</time></p>
                </div>
                <button type="button" disabled={busy} aria-busy={restoring === item.id}
                  aria-label={zh ? `恢复并打开：${item.title}` : `Restore and open: ${item.title}`}
                  className="rounded-lg bg-stone-900 px-3 py-2 text-sm text-white disabled:opacity-60 pointer-coarse:min-h-11"
                  onClick={() => void run(() => restore(item))}>
                  {restoring === item.id ? (zh ? "正在恢复…" : "Restoring…") : (zh ? "恢复并打开" : "Restore and open")}
                </button>
              </li>)}
            </ul> : <p role="status">{zh ? "最近没有删除的课程。" : "No recently deleted courses."}</p>}
          </> : !error ? <p role="status">{zh ? "正在读取…" : "Loading deleted courses…"}</p> : null}
        </> : panel === "files" ? <>
          <div className="mb-5 flex flex-wrap gap-2">
            <button type="button" disabled={busy} className="rounded-lg bg-stone-900 px-4 py-2 text-white" onClick={() => void run(async () => openCourse(await api.generateLesson({ startBlank: true })))}>{zh ? "新建课程" : "New course"}</button>
            <button type="button" disabled={busy} className="rounded-lg border px-4 py-2" onClick={() => upload.current?.click()}>{zh ? "导入 RIDOC" : "Import RIDOC"}</button>
            <button type="button" disabled={busy} className="rounded-lg border px-4 py-2" onClick={() => showPanel("deleted")}>{zh ? "最近删除" : "Recently deleted"}</button>
            <a href="/visual-lab" target="_blank" rel="noopener" className="rounded-lg border px-4 py-2">{zh ? "交互板书示例 ↗" : "Interactive examples ↗"}</a>
            <input ref={upload} type="file" accept=".ridoc" className="hidden" aria-label="Import RIDOC file" onChange={event => { const file = event.target.files?.[0]; if (file) void run(async () => openCourse(await api.importRidoc(file))); event.target.value = ""; }} />
          </div>
          <div className="space-y-2">{workspace?.packages.flatMap(course => course.lessons.map(lesson => <button key={`${course.id}:${lesson.id}`} disabled={busy} className="block w-full rounded-xl border p-3 text-left hover:bg-stone-50" onClick={() => void run(() => openCourse({ active_lesson_id: lesson.id }))}>{lesson.title}</button>))}</div>
          {workspace && !workspace.packages.some(course => course.lessons.length > 0) ? <p className="text-sm text-stone-500">{zh ? "新建课程或导入 RIDOC 文件即可开始。" : "Create a course or open a RIDOC file to get started."}</p> : null}
        </> : <>
          <p className="mb-4 text-sm text-stone-600">Personal model credentials stay on this device. Cloud AI requires an internet connection.</p>
          <div className="mb-5 rounded-xl border p-3">
            <button disabled={busy || Boolean(modelLogin)} className="rounded-lg border px-3 py-2" onClick={() => void run(async () => { setLoginMessage(""); setModelLogin(await api.startCodexConnectionLogin()); })}>Connect your ChatGPT account</button>
            {modelLogin ? <div className="mt-3 space-y-2 text-sm"><a href={modelLogin.verification_url} target="_blank" rel="noreferrer" className="underline">Open account authorization</a><p>Authorization code: <strong>{modelLogin.user_code}</strong></p><button onClick={() => void run(async () => { await api.cancelCodexLogin(modelLogin.login_id); setModelLogin(null); })}>Cancel connection</button></div> : null}
            {loginMessage ? <p role="status" className="mt-2 text-sm">{loginMessage}</p> : null}
          </div>
          <label className="block text-sm">Provider<select aria-label="Model provider" value={provider} onChange={event => { setProvider(event.target.value); setKey(""); setConfig({}); }} className="mt-1 block w-full rounded-lg border p-2">{providers.map(item => <option key={item.provider} value={item.provider}>{item.label}{item.configured ? " · Connected" : ""}</option>)}</select></label>
          <label className="mt-4 block text-sm">API key<input aria-label="Personal API key" type="password" autoComplete="off" value={key} onChange={event => setKey(event.target.value)} className="mt-1 block w-full rounded-lg border p-2" /></label>
          {selected?.configuration_fields?.map(field => <label key={field.name} className="mt-4 block text-sm">{field.label}<input value={config[field.name] || ""} onChange={event => setConfig(value => ({ ...value, [field.name]: event.target.value }))} placeholder={field.placeholder} className="mt-1 block w-full rounded-lg border p-2" /></label>)}
          <div className="mt-5 flex gap-3"><button disabled={busy || !provider || !key.trim()} className="rounded-lg bg-stone-900 px-4 py-2 text-white disabled:opacity-40" onClick={() => void run(saveKey)}>Save API key</button>
            {selected?.configured ? <button disabled={busy} className="rounded-lg border px-4 py-2" onClick={() => void run(async () => { await api.deleteModelCredential(provider); setProviders(await api.getModelCredentials()); window.dispatchEvent(new Event(MODEL_CREDENTIALS_CHANGED_EVENT)); })}>Remove key</button> : null}</div>
        </>}
    </dialog>, document.body) : null}
  </>;
}
