import { Extension, type Editor } from "@tiptap/core";
import { Plugin } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import { closeHistory } from "@tiptap/pm/history";
import type { Node } from "@tiptap/pm/model";

function decorate(doc: Node) {
  const decorations: Decoration[] = [];
  let columns: number | null = null;
  doc.forEach((node, pos) => {
    const a = node.attrs;
    if (a.sectionColumns === 1 || a.sectionColumns === 2) columns = a.sectionColumns;
    const attrs: Record<string, string> = {};
    if (columns !== null || a.spanColumns === true)
      attrs["data-oc-flow"] = String(a.spanColumns === true ? 1 : columns);
    if (a.breakBefore === "page" || a.breakBefore === "column") attrs["data-flow-break"] = a.breakBefore;
    if (a.guardLines) attrs["data-guard-lines"] = "true";
    if (Object.keys(attrs).length) decorations.push(Decoration.node(pos, pos + node.nodeSize, attrs));
  });
  return DecorationSet.create(doc, decorations);
}

// Keep the flat block index intact for selections, citations, versions and board locations.
export const FlowLayout = Extension.create({
  name: "flowLayout",
  addGlobalAttributes() {
    const stored = { default: null, rendered: false, keepOnSplit: false };
    return [
      {
        types: [
          "paragraph",
          "heading",
          "image",
          "table",
          "bulletList",
          "orderedList",
          "blockquote",
          "codeBlock",
          "blockMath",
          "interactiveVisualBlock",
          "resourceVisualBlock",
          "citationReference",
          "horizontalRule",
          "pageBreak",
        ],
        attributes: { sectionColumns: stored, spanColumns: stored, breakBefore: stored, guardLines: stored },
      },
    ];
  },
  addProseMirrorPlugins() {
    const plugin: Plugin<DecorationSet> = new Plugin<DecorationSet>({
      state: {
        init: (_, state) => decorate(state.doc),
        apply: (tr, current) => (tr.docChanged ? decorate(tr.doc) : current),
      },
      props: { decorations: (state) => plugin.getState(state) },
    });
    return [plugin];
  },
});

export function setSection(
  editor: Editor,
  change: "start" | "span" | "break" | "reset",
  value: number | string | boolean | null,
) {
  if (!editor.isEditable) return;
  const {
    doc,
    tr,
    selection: { from, to },
  } = editor.state;
  const start = Math.min(doc.childCount - 1, doc.resolve(from).index(0));
  const end = to > from ? Math.min(doc.childCount - 1, doc.resolve(to - 1).index(0)) : start;
  const patch =
    change === "start"
      ? { sectionColumns: value, spanColumns: null }
      : change === "break"
        ? { breakBefore: value }
        : change === "span"
          ? { spanColumns: value }
          : { sectionColumns: null, spanColumns: null, breakBefore: null };
  doc.forEach((node, pos, i) => {
    if (
      i < start ||
      i > (change === "start" || change === "break" ? start : end) ||
      !("sectionColumns" in node.attrs)
    )
      return;
    tr.setNodeMarkup(pos, undefined, { ...node.attrs, ...patch });
  });
  if (tr.docChanged) editor.view.dispatch(closeHistory(tr));
}
