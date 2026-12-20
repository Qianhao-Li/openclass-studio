import { NodeSelection } from "@tiptap/pm/state";
import { figureAction, figureExpansion, setFigureAction } from "./figure-actions";
import { Node as TiptapNode } from "@tiptap/core";
import { requestFrameView, validSnapshot, type ReadingSnapshot } from "../board-visuals/reading-snapshot";
import { classroomQuiz, quizTransport } from "../learner/classroom-quiz";
import { api } from "../../lib/api";
import { writeTextToClipboard } from "../../lib/clipboard";
import { loadNearbyFigure } from "../board-visuals/nearby";

type VisualView = {
  spec?: unknown;
  title: string;
  description: string;
  srcdoc: string;
  channel: string;
  preview_png: string;
};

export const InteractiveVisualBlock = TiptapNode.create<{ client: typeof api; lessonId: string }>({
  name: "interactiveVisualBlock",
  group: "block",
  atom: true,
  selectable: true,

  addOptions() {
    return { client: api, lessonId: "" };
  },

  addAttributes() {
    return {
      artifactHash: { default: "", parseHTML: (element) => element.getAttribute("data-artifact-hash") ?? "" },
      tableBinding: { default: null, rendered: false, keepOnSplit: false },
      blockId: { default: null, rendered: false, keepOnSplit: false },
      componentId: { default: "", parseHTML: (element) => element.getAttribute("data-component-id") ?? "" },
      title: { default: "Interactive visualization", parseHTML: (element) => element.getAttribute("data-title") ?? "Interactive visualization" },
      height: { default: 560, parseHTML: (element) => Number(element.getAttribute("data-height")) || 560 },
    };
  },

  parseHTML() {
    return [{ tag: 'section[data-type="interactive-visual-block"]' }];
  },

  renderHTML({ node }) {
    return ["section", {
      "data-type": "interactive-visual-block",
      "data-artifact-hash": node.attrs.artifactHash,
      "data-component-id": node.attrs.componentId,
      "data-title": node.attrs.title,
      "data-height": node.attrs.height,
    }, ["p", {}, node.attrs.title], ["p", {}, "Interactive visualization"]];
  },

  renderText({ node }) {
    return "Interactive visualization: " + node.attrs.title;
  },

  addNodeView() {
    const { client, lessonId } = this.options;
    return ({ node, editor, getPos }) => {
      const controller = new AbortController();
      const dom = document.createElement("section");
      dom.className = "word-editor__interactive-visual";
      dom.dataset.type = "interactive-visual-block";
      dom.dataset.componentId = node.attrs.componentId;
      dom.contentEditable = "false";
      dom.setAttribute("aria-busy", "true");

      dom.setAttribute("aria-label", String(node.attrs.title));
      const toolbar = document.createElement("div");
      toolbar.className = "oc-figure-tools";
      const heading = document.createElement("strong");
      heading.textContent = node.attrs.title;
      const reference = figureAction(document, "reference", "Reference");
      reference.addEventListener("click", () => {
        const position = getPos();
        if (typeof position !== "number") return;
        const selection = NodeSelection.create(editor.state.doc, position);
        const repeat = selection.eq(editor.state.selection);
        const transaction = editor.state.tr.setSelection(selection);
        editor.view.dispatch(transaction);
        if (repeat) editor.emit("selectionUpdate", {editor, transaction});
      });
      const expand = figureExpansion(dom, "Expand", "Collapse");
      const copy = figureAction(document, "copy", "Copy reading");
      copy.disabled = true;
      toolbar.append(heading, reference, expand, copy);

      const frame = document.createElement("iframe");
      frame.title = node.attrs.title;
      // Reserve the saved figure height before starting the request. Inserting
      // an iframe at response time can move the reader's next click target.
      frame.style.visibility = "hidden";
      frame.setAttribute("sandbox", "allow-scripts");
      frame.referrerPolicy = "no-referrer";
      frame.style.height = Math.max(120, Math.min(1000, Number(node.attrs.height) || 560)) + "px";
      const status = document.createElement("p");
      status.setAttribute("role", "status");
      status.textContent = "Loading interactive figure…";
      status.className = "oc-figure-loading";
      const preview = document.createElement("img");
      preview.alt = node.attrs.title;
      preview.hidden = true;
      const caption = document.createElement("p");
      caption.className = "oc-figure-description";
      dom.append(toolbar, frame, preview, status, caption);

      if (node.attrs.bindingStatus === "snapshot" || node.attrs.bindingStatus === "partial") {
        const notice = document.createElement("small");
        notice.textContent = node.attrs.bindingStatus === "snapshot" ? "Saved chart snapshot" : "Some series are snapshots";
        toolbar.after(notice);
      }
      let view: VisualView | undefined;
      let reading: ReadingSnapshot | undefined;
      let readyTimeout: ReturnType<typeof setTimeout> | undefined;

      function fallback() {
        clearTimeout(readyTimeout);
        dom.setAttribute("aria-busy", "false");
        frame.hidden = true;
        status.classList.remove("oc-figure-loading");
        preview.hidden = !view?.preview_png;
        copy.disabled = true;
        status.textContent = preview.hidden ? "Interactive figure unavailable." : "Showing the saved preview.";
      }

      window.addEventListener("message", (event) => {
        if (!view || event.source !== frame.contentWindow || event.origin !== "null" || event.data?.channel !== view.channel) {
          return;
        }
        if (event.data.type === "ready") {
          clearTimeout(readyTimeout);
          frame.hidden = false;
          frame.style.removeProperty("visibility");
          status.classList.remove("oc-figure-loading");
          dom.setAttribute("aria-busy", "false");
          status.textContent = "";
          copy.disabled = false;
          dom.dataset.visualReady = "true";
        }
        if (event.data.type === "layout" && Number.isFinite(event.data.height)) {
          frame.style.height = Math.max(52, Math.min(1800, event.data.height)) + "px";
        }
        if (event.data.type === "board_reading" && validSnapshot(event.data.view)) {
          reading = event.data.view;
        }
        if (event.data.type === "error") fallback();
      }, { signal: controller.signal });

      copy.addEventListener("click", async () => {
        if (!view) return;
        copy.disabled = true;
        status.textContent = "Copying reading…";
        try {
          const current = await requestFrameView(frame, view.channel, false).catch(() => reading);
          const text = [view.title, current?.text || view.description].filter(Boolean).join("\n");
          if (controller.signal.aborted) return;
          const copied = await writeTextToClipboard(text);
          status.textContent = copied ? "Reading copied." : "Could not copy reading.";
          setFigureAction(copy, copied ? "copied" : "failed", status.textContent);
        } finally {
          if (!controller.signal.aborted && !frame.hidden) copy.disabled = false;
        }
      }, { signal: controller.signal });

      loadNearbyFigure(dom, controller.signal, () => {
        if (!lessonId || !/^[0-9a-f]{64}$/.test(node.attrs.artifactHash)) {
          fallback();
          return;
        }
        const path = "/api/lessons/" + encodeURIComponent(lessonId) + "/interactive-artifacts/" + node.attrs.artifactHash;
        void client.request<VisualView>(path, { signal: controller.signal }).then((result) => {
          if (controller.signal.aborted) return;
          view = result;
          frame.title = result.title;
          heading.textContent = result.title;
          caption.textContent = result.description;
          if (result.preview_png) preview.src = "data:image/png;base64," + result.preview_png;
          const sheet = editor.isEditable && client === api && classroomQuiz(frame,result.spec,result.channel,controller.signal,
            quizTransport(client.request, lessonId, String(node.attrs.artifactHash), String(node.attrs.componentId), () => !controller.signal.aborted && editor.isEditable));
          frame.srcdoc = sheet || result.srcdoc;
          readyTimeout = setTimeout(fallback, 15000);
        }).catch(() => {
          if (!controller.signal.aborted) fallback();
        });
      });

      return {
        dom,
        ignoreMutation: () => true,
        stopEvent: (event) => toolbar.contains(event.target as Node),
        destroy() {
          controller.abort();
          clearTimeout(readyTimeout);
        },
      };
    };
  },
});
