import { Extension, Mark, type Editor } from "@tiptap/core";
import { Fragment, type Node as PMNode } from "@tiptap/pm/model";
import { Plugin, TextSelection } from "@tiptap/pm/state";
import { closeHistory } from "@tiptap/pm/history";

function scriptMark(name: string, tag: string, other: string) {
  return Mark.create({ name, excludes: other, parseHTML: () => [{ tag }], renderHTML: () => [tag, 0] });
}
export const Scripts = [
  scriptMark("superscript", "sup", "subscript"),
  scriptMark("subscript", "sub", "superscript"),
];
const stored = { default: null, rendered: false, keepOnSplit: false };
function property(key: string, css: string, valid: RegExp, suffix = "") {
  return {
    default: null,
    parseHTML: (el: HTMLElement) => {
      const v = el.style.getPropertyValue(css);
      if (!v || (suffix && !v.endsWith(suffix))) return null;
      const raw = suffix ? v.slice(0, -suffix.length) : v;
      return valid.test(raw) ? (suffix ? Number(raw) : raw) : null;
    },
    renderHTML: (a: Record<string, unknown>) =>
      a[key] != null && valid.test(String(a[key])) ? { style: css + ":" + a[key] + suffix } : {},
  };
}
const pt = /^\d{1,3}(\.\d+)?$/;
const flag = (key: string, css: string) => ({
  default: null,
  renderHTML: (a: Record<string, unknown>) => (a[key] ? { style: css + ":avoid" } : {}),
});
const color = /^#[0-9a-fA-F]{6}$/;
export const paragraphKeys = [
  "spaceBefore",
  "spaceAfter",
  "leading",
  "firstIndent",
  "leftIndent",
  "keepNext",
  "keepLines",
  "textAlign",
] as const;
export type Section = { pos: number; end: number; level: number; title: string; id: string; number: string };
export function chapters(doc: PMNode) {
  const list: Section[] = [],
    path: number[] = [],
    open: Section[] = [],
    counts: number[] = [];
  doc.forEach((node, pos) => {
    if (node.type.name !== "heading" || node.attrs.tocTitle) return;
    const level = Number(node.attrs.level) || 1;
    while (open.length && open.at(-1)!.level >= level) open.pop()!.end = pos;
    path.length = open.length;
    counts.length = open.length + 1;
    counts[open.length] = (counts[open.length] || 0) + 1;
    path.push(counts[open.length]);
    const title = node
      .textBetween(0, node.content.size, " ", (leaf) => leaf.attrs.latex ?? leaf.attrs.alt ?? "")
      .trim();
    const item = {
      pos,
      end: doc.content.size,
      level,
      title,
      id: String(node.attrs.blockId || node.attrs.id || pos),
      number: path.join("."),
    };
    list.push(item);
    open.push(item);
  });
  return list;
}
function entries(doc: PMNode) {
  const { listItem, paragraph } = doc.type.schema.nodes;
  const items = chapters(doc)
    .filter((c) => c.title)
    .map((c) => listItem.create(null, paragraph.create(null, doc.type.schema.text(c.title))));
  return items.length ? items : [listItem.create(null, paragraph.create(null, doc.type.schema.text("…")))];
}
export function insertContents(editor: Editor, label: string) {
  const { doc, tr, schema } = editor.state;
  let existing = -1;
  doc.forEach((n, p) => {
    if (n.attrs.liveContents) existing = p;
  });
  if (existing >= 0) {
    editor.commands.setTextSelection(existing + 3);
    editor.commands.scrollIntoView();
    return;
  }
  const title = schema.nodes.heading.create({ level: 2, tocTitle: true }, schema.text(label));
  const list = schema.nodes.orderedList.create({ liveContents: true }, entries(doc));
  editor.view.dispatch(
    closeHistory(tr).insert(0, [title, list]).setSelection(TextSelection.create(tr.doc, 1)).scrollIntoView(),
  );
}
export function moveChapter(editor: Editor, from: Section, to: Section, after: boolean) {
  const dest = after ? to.end : to.pos;
  if (dest >= from.pos && dest <= from.end) return;
  const { doc, tr } = editor.state;
  const moved = doc.slice(from.pos, from.end).content;
  const target = dest > from.end ? dest - (from.end - from.pos) : dest;
  tr.delete(from.pos, from.end).insert(target, moved);
  editor.view.dispatch(
    closeHistory(tr)
      .setSelection(TextSelection.create(tr.doc, target + 1))
      .scrollIntoView(),
  );
}
export const Authoring = Extension.create({
  name: "documentAuthoring",
  addGlobalAttributes() {
    return [
      {
        types: ["paragraph", "heading"],
        attributes: {
          leading: property("leading", "line-height", /^\d{1,3}(\.\d+)?(pt)?$/),
          spaceBefore: property("spaceBefore", "margin-top", pt, "pt"),
          spaceAfter: property("spaceAfter", "margin-bottom", pt, "pt"),
          firstIndent: property("firstIndent", "text-indent", /^-?\d{1,3}(\.\d+)?$/, "pt"),
          leftIndent: property("leftIndent", "padding-left", pt, "pt"),
          keepNext: flag("keepNext", "break-after"),
          keepLines: flag("keepLines", "break-inside"),
          authorNote: {
            ...stored,
            rendered: true,
            renderHTML: (a) =>
              a.authorNote ? { "data-author-note": "true", title: String(a.authorNote).slice(0, 1000) } : {},
          },
        },
      },
      {
        types: ["heading"],
        attributes: {
          tocTitle: stored,
          outlineNumber: {
            default: null,
            renderHTML: (a) => (a.outlineNumber ? { "data-outline-number": a.outlineNumber } : {}),
          },
        },
      },
      { types: ["image"], attributes: { textAlign: stored, wrap: stored } },
      {
        types: ["orderedList"],
        attributes: {
          liveContents: {
            ...stored,
            rendered: true,
            renderHTML: (a) => (a.liveContents ? { "data-live-contents": "true" } : {}),
          },
        },
      },
      {
        types: ["tableCell", "tableHeader"],
        attributes: { cellFill: property("cellFill", "background-color", color) },
      },
      {
        types: [
          "paragraph",
          "heading",
          "orderedList",
          "bulletList",
          "image",
          "blockMath",
          "blockquote",
          "codeBlock",
          "interactiveVisualBlock",
          "table",
          "resourceVisualBlock",
        ],
        attributes: {
          handoutRole: {
            ...stored,
            rendered: true,
            renderHTML: (a) =>
              ["answer", "solution", "question", "teacher"].includes(a.handoutRole)
                ? { "data-handout-role": a.handoutRole }
                : {},
          },
        },
      },
    ];
  },
  addProseMirrorPlugins() {
    return [
      new Plugin({
        appendTransaction(transactions, _, state) {
          if (!transactions.some((t) => t.docChanged && !t.getMeta("preventUpdate"))) return null;
          const tr = state.tr;
          if (state.doc.content.content.some((n) => n.attrs.outlineNumber)) {
            for (const c of chapters(state.doc)) {
              const n = state.doc.nodeAt(c.pos)!;
              if (n.attrs.outlineNumber !== c.number)
                tr.setNodeMarkup(c.pos, undefined, { ...n.attrs, outlineNumber: c.number });
            }
          }
          state.doc.forEach((node, pos) => {
            if (node.type.name !== "orderedList" || !node.attrs.liveContents) return;
            const next = Fragment.fromArray(entries(state.doc));
            if (!node.content.eq(next)) {
              const start = tr.mapping.map(pos) + 1;
              tr.replaceWith(start, start + node.content.size, next);
            }
          });
          return tr.steps.length ? tr : null;
        },
        props: {
          handleClick(view, _pos, event) {
            if (!(event.target instanceof Element)) return false;
            const li = event.target.closest("li");
            if (!li) return false;
            let at = -1;
            view.state.doc.forEach((n, p) => {
              if (n.attrs.liveContents && view.nodeDOM(p) === li.parentElement)
                at = Array.from(li.parentElement!.children).indexOf(li);
            });
            if (at < 0) return false;
            const jump = chapters(view.state.doc).filter((c) => c.title)[at];
            if (!jump) return false;
            const dom = view.nodeDOM(jump.pos);
            if (dom instanceof HTMLElement) dom.scrollIntoView({ block: "start" });
            return true;
          },
        },
      }),
    ];
  },
});
export function selectTop(editor: Editor, patch: Record<string, unknown>) {
  const { tr, selection, doc } = editor.state;
  doc.forEach((node, p) => {
    if (
      (selection.empty ? p <= selection.from : p < selection.to) &&
      p + node.nodeSize > selection.from &&
      Object.keys(patch).some((k) => k in node.attrs)
    ) {
      tr.setNodeMarkup(p, undefined, { ...node.attrs, ...patch });
    }
  });
  if (tr.steps.length) editor.view.dispatch(closeHistory(tr));
}
export type Match = { from: number; to: number };
export function findText(doc: PMNode, needle: string, matchCase: boolean, bodyOnly: boolean) {
  const matches: Match[] = [];
  if (!needle) return matches;
  const pattern = new RegExp(needle.replace(/[.*+?^$()|[\]\\]/g, "\\$&"), matchCase ? "gu" : "giu");
  doc.descendants((n, pos) => {
    if (
      n.type.name === "codeBlock" ||
      n.attrs.liveContents ||
      n.attrs.tocTitle ||
      n.type.name === "citationReference"
    )
      return false;
    if (!n.isTextblock) return;
    if (bodyOnly && (n.type.name !== "paragraph" || doc.resolve(pos).depth > 0)) return false;
    let s = "";
    n.forEach((c) => {
      s += c.isText && !c.marks.some((m) => m.type.name === "code") ? c.text : "\0".repeat(c.nodeSize);
    });
    for (const match of s.matchAll(pattern)) {
      const from = pos + 1 + match.index;
      matches.push({ from, to: from + match[0].length });
    }
    return false;
  });
  return matches;
}
export function replaceText(editor: Editor, matches: Match[], replacement: string) {
  const { doc, tr, schema } = editor.state;
  for (const { from, to } of matches.slice().reverse()) {
    if (replacement) tr.replaceWith(from, to, schema.text(replacement, doc.nodeAt(from)?.marks));
    else tr.delete(from, to);
  }
  if (tr.steps.length) editor.view.dispatch(closeHistory(tr));
}
export function formatBlocks(editor: Editor, patch: Record<string, unknown>, same = false, paint = false) {
  const { tr, selection, doc, schema } = editor.state;
  const current = selection.$from.parent;
  const chosen = editor.getAttributes("textStyle");
  doc.descendants((node, pos) => {
    if (node.attrs.liveContents || node.attrs.tocTitle) return false;
    if (!["paragraph", "heading"].includes(node.type.name)) return;
    if (
      same
        ? node.type === current.type && node.attrs.level === current.attrs.level
        : selection.from < pos + node.nodeSize && selection.to >= pos
    ) {
      tr.setNodeMarkup(pos, undefined, { ...node.attrs, ...patch });
      if (paint && node.content.size) {
        const a = pos + 1,
          b = a + node.content.size;
        for (const mark of ["bold", "italic", "underline", "textStyle"]) {
          tr.removeMark(a, b, schema.marks[mark]);
          if (editor.isActive(mark))
            tr.addMark(a, b, schema.marks[mark].create(mark === "textStyle" ? chosen : null));
        }
      }
    }
    return false;
  });
  if (tr.steps.length) editor.view.dispatch(closeHistory(tr));
}
