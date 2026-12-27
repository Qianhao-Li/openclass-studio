"use client";

import { useMemo, useState } from "react";
import { ChevronDown, FilePenLine, History } from "lucide-react";

import type { JSONContent } from "@tiptap/core";
import type { CommitRecord, RidocHistoryPage } from "../../types";
import type { ContentAction, DocumentRangeAnchor } from "../../types/content-actions";

export type EditHistory = {
  page?: RidocHistoryPage | null;
  preview?: (target: CommitRecord, documentOnly: boolean, onShown: (current: () => boolean) => void) => Promise<void>;
};

const labels = {
  "saved": "Board changes",
  "withdrawn": "Undone board changes",
  "edited": "Edited {count}",
  "style": "Format {count}",
  "before": "Before",
  "after": "After",
  "layout": "Page settings changed",
  "previous": "Back to board after turn {count}"
};
function t(key: keyof typeof labels, params?: { count: number }) {
  return labels[key].replace("{count}", String(params?.count ?? ""));
}

type Previous = { point: CommitRecord; reply: CommitRecord; action?: ContentAction };
type Edit = { before: CommitRecord; after: CommitRecord; action?: ContentAction; previous?: Previous; round: number };

export function useReplyEdits(commits: CommitRecord[], page: EditHistory["page"],
                              messages: { role: string; status?: string; commitId?: string | null }[]) {
  return useMemo(() => {
    const nodes = new Map(commits.map(node => [node.id, node]));
    const actions = new Map(page?.document_history?.actions?.map(action => [action.id, action]));
    const ends = new Map(page?.nodes.filter(n => n.kind === "M").map(n => [n.id, n.continuation_node_id || n.id]));
    const edits = new Map<string, Edit>();
    for (const after of commits) {
      const meta = after.metadata;
      if (meta?.history_node_kind !== "document" || !meta.transaction_id || after.parent_ids.length !== 1) continue;
      const before = nodes.get(after.parent_ids[0]);
      if (before?.metadata?.history_node_kind !== "chat" || before.metadata.transaction_id !== meta.transaction_id) continue;
      edits.set(before.id, { before, after, action: actions.get(after.id), round: 0 });
    }
    // Count visible replies, not document operations. A chat-only turn carries
    // the board at that turn; a paired turn ends at its saved board change.
    let previous: Previous | undefined;
    let round = 0;
    for (const message of messages) {
      if (message.role !== "assistant" || message.status !== "ready" || !message.commitId) continue;
      const edit = edits.get(message.commitId);
      if (edit) { edit.previous = previous; edit.round = round; }
      const id = ends.get(message.commitId);
      const end = id && nodes.get(id);
      const replay = id && page?.replay_documents?.[id];
      const point = end && replay ? { ...end, snapshot: replay }
        : end && !page?.learning_node_ids?.length ? end : undefined;
      const reply = nodes.get(message.commitId);
      previous = point && reply ? { point, reply, action: actions.get(point.id) } : undefined;
      round++;
    }
    return edits;
  }, [commits, page, messages]);
}

async function locatePrevious(area: HTMLElement | null, target: Previous, history: EditHistory, current: () => boolean) {
  const { reply, point, action } = target;
  const row = Array.from(area?.querySelectorAll<HTMLElement>("[data-course-message]") ?? [])
    .find(el => el.dataset.courseMessage === reply.id && el.dataset.courseSpeaker === "user");
  const motion = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
  if (area && row) area.scrollTo({ top: area.scrollTop + row.getBoundingClientRect().top - area.getBoundingClientRect().top - 12, behavior: motion });
  // The existing editor locator waits for this exact snapshot to mount.
  const snapshot = point.snapshot;
  let anchors: DocumentRangeAnchor[] = [];
  if (!anchors.length) {
    const fragment = action?.range_projection?.fragments.find(f => f.precision === "exact" && (f.after.length || f.after_marker));
    if (fragment) anchors = fragment.after.length ? fragment.after : [fragment.after_marker!];
  }
  if (!anchors.length && point.id !== reply.id) {
    const before = (reply.snapshot.content_json as JSONContent).content ?? [];
    const after = (snapshot.content_json as JSONContent).content ?? [];
    const first = after.findIndex((block, i) => JSON.stringify(block) !== JSON.stringify(before[i]));
    if (first >= 0) anchors = [{ kind: "node", path: [first], start: 0, end: 0 }];
  }
  if (!current()) return;
  window.dispatchEvent(new CustomEvent("openclass:locate-history-range", {detail: {
    documentId: snapshot.id, expectedJson: snapshot.content_json, expectedText: snapshot.content_text,
    anchors, focus: anchors[0], behavior: motion,
  }}));
}

function preview(node: JSONContent, index: number): React.ReactNode {
  const content = node.text ?? node.attrs?.latex ?? node.attrs?.alt ?? node.content?.map(preview) ?? "◻";
  const marks = node.marks ?? [];
  const has = (type: string) => marks.some(mark => mark.type === type);
  return <span key={index} style={{
    fontWeight: has("bold") || node.type === "heading" ? 700 : undefined,
    fontStyle: has("italic") ? "italic" : undefined,
    textDecoration: has("underline") ? "underline" : has("strike") ? "line-through" : undefined,
    color: marks.find(mark => mark.type === "textStyle")?.attrs?.color,
  }}>{content}{node.type === "tableCell" ? "  " : node.type === "tableRow" ? "\n" : ""}</span>;
}

// Compare the saved rich blocks only when opened. Formatting-only edits still
// have two sides even if the plain text is identical.
function SavedDifference({ edit }: { edit: Edit }) {
  const docs = [edit.before.snapshot, edit.after.snapshot];
  const [a, b] = docs.map(doc => (doc.content_json as JSONContent).content ?? []);
  const same = (i: number, j: number) => JSON.stringify(a[i]) === JSON.stringify(b[j]);
  let start = 0, left = a.length, right = b.length;
  while (start < left && start < right && same(start, start)) start++;
  while (start < left && start < right && same(left - 1, right - 1)) { left--; right--; }
  return <div className="mt-1 max-h-64 space-y-1 overflow-auto break-words rounded-md border border-current/10 p-1 select-text">
    {[a.slice(start, left), b.slice(start, right)].map((blocks, i) => blocks.length > 0 && (
      <div key={i} className={i ? "rounded bg-emerald-500/10 p-2" : "rounded bg-rose-500/10 p-2"}>
        <div className="mb-1 font-medium">{i ? t("after") : t("before")}</div>
        {blocks.map((block, k) => <div key={k} className="whitespace-pre-wrap [overflow-wrap:anywhere]">{preview(block, k)}</div>)}
      </div>
    ))}
    {JSON.stringify(docs[0].page_settings) !== JSON.stringify(docs[1].page_settings) && <p>{t("layout")}</p>}
  </div>;
}

export function ReplyEdits({ edit, history }: { edit?: Edit; history: EditHistory }) {
  const [expanded, setExpanded] = useState(false);
  if (!edit) return null;
  const id = edit.after.id;
  const inactive = history.page?.document_history?.withdrawn_node_ids?.includes(id) || edit.action?.status === "withdrawn";
  const target = edit.previous;
  const changes = edit.action?.changes ?? [];
  const style = changes.filter(c => c.deleted === c.inserted && !c.deleted.includes("\ufffc")).length;
  const insert = changes.filter(c => !c.deleted && c.inserted).length;
  const remove = changes.filter(c => c.deleted && !c.inserted).length;
  const replace = changes.length - style - insert - remove;
  const button = "inline-flex min-h-7 items-center gap-1 rounded-md px-1.5 hover:bg-black/5 focus-visible:outline dark:hover:bg-white/10";
  return <div className="ms-9 mt-1 min-w-0 text-xs text-[var(--muted)]" data-reply-edit={id}>
    <div className="flex flex-wrap items-center gap-x-1">
      <button type="button" className={button} aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        <FilePenLine size={14} aria-hidden />{inactive ? t("withdrawn") : t("saved")}
        {insert > 0 && <span className="text-emerald-700 dark:text-emerald-400">+{insert}</span>}
        {remove > 0 && <span className="text-rose-700 dark:text-rose-400">−{remove}</span>}
        {replace > 0 && <span>{t("edited", { count: replace })}</span>}
        {style > 0 && <span>{t("style", { count: style })}</span>}
        <ChevronDown size={13} aria-hidden className={expanded ? "rotate-180" : ""}/>
      </button>
      {history.preview && target &&
        <button type="button" className={button} onClick={event => {
          const area = event.currentTarget.closest<HTMLElement>("[data-chat-scroll-area]");
          void history.preview?.(target.point, true, current => void locatePrevious(area, target, history, current));
        }}>
          <History size={13} aria-hidden />{t("previous", { count: edit.round })}
        </button>}
    </div>
    {expanded && <SavedDifference edit={edit} />}
  </div>;
}
