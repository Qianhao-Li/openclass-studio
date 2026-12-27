import { reviewControl } from "./data-review-control";
import { Extension } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import type { Node as ProseMirrorNode } from "@tiptap/pm/model";
import { Decoration, DecorationSet } from "@tiptap/pm/view";


/** Keep course locators through JSON edits without copying them into pasted HTML. */
export const BoardBlockIdentity = Extension.create({
  name: "boardBlockIdentity",
  addProseMirrorPlugins() {
    const key = new PluginKey<DecorationSet>("board-data-notices");
    function notices(doc: ProseMirrorNode) {
      const found: Decoration[] = [];
      doc.descendants((node, pos) => {
        const status = node.attrs.bindingStatus;
        if (status === "review") {
          const control = reviewControl(node, pos, {title:"Review updated data", question:"Question", confirm:"Mark reviewed", saving:"Saving review", missing:"Restore the missing or invalid source to review these readings."});
          if (control) { found.push(control); return; }
        }
        if (status === "review" || (status === "snapshot" && node.type.name !== "interactiveVisualBlock")) {
          const label = status === "review" ? "Data changed. Review this explanation." : "Saved data snapshot";
          found.push(Decoration.node(pos, pos + node.nodeSize, {
            "data-board-data-note": label, "aria-description": label,
          }));
        }
      });
      return DecorationSet.create(doc, found);
    }
    return [new Plugin({
      key,
      state: { init: (_, state) => notices(state.doc),
        apply: (tr, previous) => tr.docChanged ? notices(tr.doc) : previous },
      props: { decorations: state => key.getState(state) },
    })];
  },
  addGlobalAttributes() {
    return [{
      types: ["paragraph", "heading", "codeBlock", "blockquote", "bulletList", "orderedList", "listItem", "table", "tableRow", "tableCell", "tableHeader", "image", "inlineMath", "blockMath", "resourceVisualBlock", "horizontalRule"],
      attributes: {
        id: { default: null, rendered: false, keepOnSplit: false },
        blockId: { default: null, rendered: false, keepOnSplit: false },
      },
    }, {
      types: ["paragraph", "heading", "tableCell", "tableHeader", "blockMath", "interactiveVisualBlock"],
      attributes: {
        dataFormula: { default: null, rendered: false, keepOnSplit: false },
        dataReview: { default: null, rendered: false, keepOnSplit: false },
        bindingStatus: { default: null, rendered: false, keepOnSplit: false },
      },
    }];
  },
});
