"use client";

import { LoaderCircle, MessageCircle, ThumbsDown, ThumbsUp, X } from "lucide-react";
import { createContext, useContext, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { HistoryActionCount } from "./history-action-menu";
import { useStudioApi } from "../../contexts/studio-api-context";

type Entry = { count?: number; vote?: number };
type Feedback = {
  entries: Record<string, Entry> | undefined;
  open: (node: string, title: string) => void;
  vote: (node: string, value: number) => Promise<void>;
};
const Context = createContext<Feedback | null>(null);

export function HistoryFeedbackProvider({ lesson, children }: { lesson: string; children: ReactNode }) {
  const api = useStudioApi();
  const base = `/api/workbench/v1/lessons/${encodeURIComponent(lesson)}/history/feedback`;
  const [entries, setEntries] = useState<Record<string, Entry>>();
  const [active, setActive] = useState<{node: string; title: string}>();
  const [error, setError] = useState("");
  const [attempt, retry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    void api.request<Record<string, Entry>>(base, { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) { setEntries(result); setError(""); }
    }).catch(() => { if (!controller.signal.aborted) setError("Could not load local feedback."); });
    return () => controller.abort();
  }, [api, base, attempt]);
  function update(node: string, change: Entry) {
    setEntries((items) => ({ ...items, [node]: { ...items?.[node], ...change } }));
  }
  async function vote(node: string, value: number) {
    try {
      const saved = await api.request<Entry>(base + "/" + encodeURIComponent(node), {
        method: "PUT", body: JSON.stringify({ value }),
      });
      update(node, saved);
      setError("");
    } catch {
      setError("Could not save your vote. Try again.");
    }
  }
  return <Context.Provider value={{entries, open: (node, title) => setActive({node, title}), vote}}>
    {error && <p role="alert" className="p-2 text-xs text-rose-600">{error} {!entries &&
      <button type="button" className="underline" onClick={() => retry((n) => n + 1)}>Retry</button>}</p>}
    {children}
    {active && <Comments key={active.node} title={active.title} path={base + "/" + encodeURIComponent(active.node)}
      saved={(count) => update(active.node, {count})} close={() => setActive(undefined)} />}
  </Context.Provider>;
}

export function HistoryFeedbackActions({ node, title, className }: {node: string; title: string; className: string}) {
  const {entries, open, vote} = useContext(Context)!;
  const [busy, setBusy] = useState(0);
  const countId = useId();
  const count = entries?.[node]?.count ?? 0;
  const mine = entries?.[node]?.vote ?? 0;
  return <>
    <button type="button" className={className} aria-label="Comments" aria-describedby={count ? countId : undefined} title="Comments"
      aria-haspopup="dialog" onClick={(event) => { event.stopPropagation(); open(node, title); }}>
      <MessageCircle size={14} aria-hidden />
      <span>Comments</span>
      <HistoryActionCount id={countId} count={count} />
    </button>
    {[1, -1].map((value) => {
      const Icon = busy === value ? LoaderCircle : value === 1 ? ThumbsUp : ThumbsDown;
      const label = value === 1 ? "Thumbs up" : "Thumbs down";
      return <button key={value} type="button" aria-label={label} title={entries ? label : "Loading feedback"}
        className={className + " aria-pressed:text-blue-600"} aria-describedby={mine === value ? countId + "-vote" : undefined}
        disabled={!entries || !!busy} aria-pressed={mine === value} aria-busy={busy === value}
        onClick={async (event) => {
          event.stopPropagation();
          setBusy(value);
          try { await vote(node, mine === value ? 0 : value); } finally { setBusy(0); }
        }}>
        <Icon size={14} aria-hidden className={busy === value ? "animate-spin" : mine === value ? "fill-current" : ""} />
        <span>{label}</span>
        <HistoryActionCount id={countId + "-vote"} count={mine === value ? 1 : 0} />
      </button>;
    })}
  </>;
}

function Comments({ path, title, saved, close }: {
  path: string; title: string; saved: (count: number) => void; close: () => void;
}) {
  const api = useStudioApi();
  const dialog = useRef<HTMLDialogElement>(null);
  const operation = useRef("");
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [items, setItems] = useState<string[]>();
  const [error, setError] = useState("");
  useEffect(() => {
    const modal = dialog.current!;
    const controller = new AbortController();
    modal.showModal();
    void api.request<string[]>(path, {signal: controller.signal}).then((comments) => {
      if (!controller.signal.aborted) setItems(comments);
    }).catch(() => { if (!controller.signal.aborted) setError("Could not load comments. Reopen to retry."); });
    return () => { controller.abort(); modal.close(); };
  }, [api, path]);
  async function submit() {
    if (busy || !body.trim()) return;
    setBusy(true);
    setError("");
    operation.current ||= crypto.randomUUID();
    try {
      const comments = await api.request<string[]>(path, { method: "POST", body: JSON.stringify({body, operation: operation.current}) });
      setItems(comments);
      saved(comments.length);
      setBody("");
      operation.current = "";
    } catch { setError("Could not save this comment. Try again."); }
    finally { setBusy(false); }
  }
  return <dialog ref={dialog} aria-label="Comments" className="fixed inset-0 m-auto max-h-[85dvh] w-[min(460px,94vw)] rounded-xl border border-gray-200 bg-white p-4 text-sm text-gray-900 shadow-lg backdrop:bg-black/30"
    onClose={(event) => { if (!event.currentTarget.open) close(); }}>
    <header className="flex items-center justify-between"><h2 className="font-semibold">Comments</h2>
      <button type="button" aria-label="Close comments" className="p-1" onClick={() => dialog.current?.close()}><X size={16} /></button></header>
    <p className="truncate text-xs text-gray-500">{title}</p>
    <p className="my-3 text-xs text-gray-500">Saved in this Studio workspace only.</p>
    {error && <p role="alert" className="text-rose-600">{error}</p>}
    {!items && !error && <p role="status">Loading comments…</p>}
    {items && <>
      <ol className="max-h-[40dvh] overflow-auto">{items.map((text, i) =>
        <li className="whitespace-pre-wrap border-t border-gray-200 py-2 [overflow-wrap:anywhere]" key={i}>{text}</li>)}</ol>
      <form className="mt-3 grid gap-2" onSubmit={(event) => { event.preventDefault(); void submit(); }}>
        <textarea aria-label="Comment body" rows={3} maxLength={10000} value={body} disabled={busy} placeholder="Write a comment…"
          className="rounded-lg border border-gray-300 p-2" onChange={(event) => { setBody(event.target.value); operation.current = ""; }} />
        <button type="submit" className="justify-self-end rounded-lg bg-blue-600 px-3 py-1.5 text-white disabled:opacity-50"
          disabled={busy || !body.trim()}>{busy ? "Saving…" : "Comment"}</button>
      </form>
    </>}
  </dialog>;
}
