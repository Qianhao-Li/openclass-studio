import type { Node as ProseMirrorNode } from "@tiptap/pm/model";
import { Decoration } from "@tiptap/pm/view";

export type ReviewWords = {
  title: string;
  question: string;
  confirm: string;
  saving: string;
  missing: string;
};

type Item = { id: string; pending: string; label: string; readings: string[]; question?: number };

function pendingItems(meta: Record<string, unknown>): Item[] {
  if (meta.version === 1 && typeof meta.pending === "string") {
    return [{ id: "group", pending: meta.pending, label: "", readings: Array.isArray(meta.readings) ? meta.readings.filter(v => typeof v === "string") : [] }];
  }
  if (meta.version !== 2 || !Array.isArray(meta.entries)) return [];
  return meta.entries.flatMap(entry => {
    if (!entry || typeof entry.id !== "string" || typeof entry.pending !== "string") return [];
    const candidate = entry.targetChanged && Array.isArray(entry.candidateQuestion) ? entry.candidateQuestion[1] : undefined;
    return [{id: entry.id, pending: entry.pending, label: String(candidate || entry.label || ""),
      question: Number.isInteger(entry.question) ? entry.question : undefined,
      readings: Array.isArray(entry.readings) ? entry.readings.filter((v:unknown) => typeof v === "string") : []}];
  });
}

export function reviewControl(node: ProseMirrorNode, pos: number, words: ReviewWords): Decoration | null {
  const meta = node.attrs.dataReview;
  if (!meta || node.attrs.bindingStatus !== "review") return null;
  const items = pendingItems(meta);
  if (!items.length) return null;
  return Decoration.widget(pos + node.nodeSize, (view, getPos) => {
    const doc = view.dom.ownerDocument;
    const panel = doc.createElement("details");
    panel.className = "oc-data-review";
    panel.contentEditable = "false";
    const summary = doc.createElement("summary");
    summary.textContent = words.title + " (" + items.length + ")";
    panel.append(summary);
    for (const item of items) {
      const row = doc.createElement("div");
      const label = doc.createElement("strong");
      label.textContent = (item.question === undefined ? "" : words.question + " " + (item.question + 1) + " · ") + item.label;
      if (label.textContent) row.append(label);
      const values = doc.createElement("p");
      values.textContent = item.pending === "unresolved" ? words.missing : item.readings.join(" / ");
      row.append(values);
      const button = doc.createElement("button");
      button.type = "button";
      button.disabled = item.pending === "unresolved" || meta.accept?.[item.id] === item.pending;
      button.textContent = meta.accept?.[item.id] === item.pending ? words.saving : words.confirm;
      button.setAttribute("aria-label", (button.textContent || "") + (label.textContent ? " · " + label.textContent : ""));
      button.addEventListener("click", () => {
        const at = getPos();
        if (!view.editable || at === undefined) return;
        const current = view.state.doc.resolve(at).nodeBefore;
        if (!current || current.attrs.blockId !== node.attrs.blockId || !current.attrs.dataReview) return;
        const actual = pendingItems(current.attrs.dataReview).find(x => x.id === item.id);
        if (!actual || actual.pending !== item.pending || item.pending === "unresolved") return;
        const review = current.attrs.dataReview;
        view.dispatch(view.state.tr.setNodeMarkup(at - current.nodeSize, undefined, {
          ...current.attrs, dataReview: {...review, accept: {...review.accept, [item.id]: item.pending}},
        }));
      });
      row.append(button);
      panel.append(row);
    }
    return panel;
  }, {side: -1, stopEvent: () => true, ignoreSelection: true});
}
