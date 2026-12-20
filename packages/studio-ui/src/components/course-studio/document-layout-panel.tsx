"use client";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import { Columns2, FileCheck2, LayoutTemplate, Download, Upload, WandSparkles } from "lucide-react";
import { closeHistory } from "@tiptap/pm/history";
import { Selection } from "@tiptap/pm/state";
import type { Editor } from "@tiptap/core";
import { useStudioApi } from "../../contexts/studio-api-context";
import type { BoardDocument, DocumentPageSettings, FormatReport, StyleTemplate } from "../../types";

import { setSection } from "./flow-layout";
import { RibbonTabButton } from "./word-editor-toolbar";
import "./document-layout.css";

type Mode = "section" | "styles" | "inspect";
type Action =
  "saveTemplate" | "deleteTemplate" | "applyTemplate" | "importTemplate" | "inspect" | "repair" | "apply";
type Props = {
  editor: Editor;
  board: BoardDocument;
  updatePage: (patch: Partial<DocumentPageSettings>) => void;
};
export function DocumentLayout({ editor, board, updatePage }: Props) {
  const [open, show] = useState(false);
  return (
    <>
      <RibbonTabButton active={open} onClick={() => show(true)}>
        {t("layout")}
      </RibbonTabButton>
      {open &&
        createPortal(
          <Tools
            key={board.id}
            editor={editor}
            board={board}
            updatePage={updatePage}
            close={() => show(false)}
          />,
          document.body,
        )}
    </>
  );
}
function Tools({ editor, board, updatePage, close }: Props & { close: () => void }) {
  const api = useStudioApi();
  const [mode, setMode] = useState<Mode>("section");
  const [name, setName] = useState("");
  const [busy, start] = useState(false);
  const [message, notify] = useState("");
  const [issues, report] = useState<FormatReport["issues"] | null>(null);
  const [gap, setGap] = useState(String(board.page_settings.column_gap_mm ?? 12.7));
  const [target, setTarget] = useState("body");
  const input = useRef<HTMLInputElement>(null);
  const latest = useRef(board);
  useEffect(() => {
    latest.current = board;
  }, [board]);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);
  const templates = board.page_settings.style_templates ?? [];
  const here = editor.state.selection.$from;
  const attrs = editor.state.doc.maybeChild(here.index(0))?.attrs;
  const [section, setStart] = useState<number | null>(attrs?.sectionColumns ?? null);
  function flow(action: Parameters<typeof setSection>[1], value: Parameters<typeof setSection>[2]) {
    setSection(editor, action, value);
    if (action === "start" || action === "reset") setStart(typeof value === "number" ? value : null);
    notify(t("applied"));
    report(null);
  }
  function jump(index: number) {
    editor.state.doc.forEach((_, pos, i) => {
      if (i === index)
        editor
          .chain()
          .focus()
          .setTextSelection(pos + 1)
          .scrollIntoView()
          .run();
    });
    close();
  }
  async function run(action: Action, extra: Record<string, unknown> = {}) {
    if (busy || !editor.isEditable) return;
    const request = new AbortController();
    abort.current = request;
    const original = editor.state.doc;
    start(true);
    notify("");
    try {
      const result = await api.formatPreview(
        {
          action,
          document: { ...board, content_json: editor.getJSON(), content_html: "", content_text: "" },
          ...extra,
        },
        request.signal,
      );
      if (request.signal.aborted || editor.isDestroyed || !editor.isEditable) return;
      if (
        latest.current.id !== board.id ||
        !original.eq(editor.state.doc) ||
        JSON.stringify(latest.current.page_settings) !== JSON.stringify(board.page_settings)
      ) {
        notify(t("changed"));
        return;
      }
      if (action !== "inspect") {
        const tree = editor.schema.nodeFromJSON(result.content);
        tree.check();
        if (!tree.eq(original)) {
          const tx = closeHistory(editor.state.tr).replaceWith(0, original.content.size, tree.content);
          tx.setSelection(
            Selection.near(tx.doc.resolve(Math.min(editor.state.selection.from, tx.doc.content.size))),
          );
          editor.view.dispatch(tx.setMeta("formatPageSettings", result.settings));
        } else if (JSON.stringify(result.settings) !== JSON.stringify(board.page_settings)) {
          updatePage({
            ...result.settings,
            style_templates: result.settings.style_templates ?? [],
            column_gap_mm: result.settings.column_gap_mm,
          });
        }
        notify(t("applied"));
        if (action === "saveTemplate") setName("");
      }
      report(action === "inspect" || action === "repair" ? result.issues : null);
    } catch {
      if (!request.signal.aborted) notify(t("failed"));
    } finally {
      if (!request.signal.aborted) start(false);
    }
  }
  function download(template: StyleTemplate) {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(
      new Blob([JSON.stringify(template, null, 2)], { type: "application/json" }),
    );
    link.download = template.name + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  return (
    <Panel title={t("layout")} close={close} wide>
      <div className="oc-layout-tools">
        <nav>
          {(
            [
              ["section", Columns2],
              ["styles", LayoutTemplate],
              ["inspect", FileCheck2],
            ] as const
          ).map(([key, Icon]) => (
            <button
              type="button"
              key={key}
              disabled={busy}
              aria-pressed={mode === key}
              onClick={() => {
                setMode(key);
                notify("");
              }}
            >
              <Icon size={16} />
              {t(key)}
            </button>
          ))}
        </nav>
        <fieldset disabled={busy}>
          {mode === "section" && (
            <>
              <p>{t("sectionHint")}</p>
              <div className="oc-layout-row">
                {([1, 2] as const).map((n) => (
                  <button key={n} type="button" aria-pressed={section === n} onClick={() => flow("start", n)}>
                    {t(n === 1 ? "one" : "two")}
                  </button>
                ))}
                <button onClick={() => flow("reset", null)}>{t("inherit")}</button>
              </div>
              <div className="oc-layout-row">
                <button
                  aria-pressed={Boolean(attrs?.spanColumns)}
                  onClick={() => flow("span", !attrs?.spanColumns || null)}
                >
                  {t("span")}
                </button>
                <button
                  aria-pressed={attrs?.breakBefore === "column"}
                  onClick={() => flow("break", attrs?.breakBefore === "column" ? null : "column")}
                >
                  {t("breakColumn")}
                </button>
                <button
                  aria-pressed={attrs?.breakBefore === "page"}
                  onClick={() => flow("break", attrs?.breakBefore === "page" ? null : "page")}
                >
                  {t("breakPage")}
                </button>
              </div>
              <form
                className="oc-layout-row"
                onSubmit={(event) => {
                  event.preventDefault();
                  updatePage({ column_gap_mm: Number(gap) });
                  report(null);
                  notify(t("applied"));
                }}
              >
                <label>
                  {t("gap")}
                  <input
                    type="number"
                    required
                    min="0"
                    max="40"
                    step="0.1"
                    value={gap}
                    onChange={(e) => setGap(e.target.value)}
                  />
                </label>
                <button type="submit">{t("setGap")}</button>
              </form>
            </>
          )}
          {mode === "styles" && (
            <>
              <p>{t("stylesHint")}</p>
              <form
                className="oc-layout-row"
                onSubmit={(e) => {
                  e.preventDefault();
                  void run("saveTemplate", { name: name.trim() });
                }}
              >
                <input
                  required
                  maxLength={60}
                  aria-label={t("name")}
                  placeholder={t("name")}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
                <button
                  className="primary"
                  disabled={!name.trim() || templates.some((x) => x.name === name.trim())}
                >
                  {t("save")}
                </button>
                <button type="button" onClick={() => input.current?.click()}>
                  <Upload size={14} />
                  {t("import")}
                </button>
                <input
                  type="file"
                  hidden
                  ref={input}
                  accept=".json"
                  onChange={async (e) => {
                    const file = e.target.files?.[0];
                    e.target.value = "";
                    if (!file) return;
                    try {
                      if (file.size > 256000) throw Error();
                      const template = JSON.parse(await file.text());
                      void run("importTemplate", { template });
                    } catch {
                      notify(t("failed"));
                    }
                  }}
                />
              </form>
              {templates.map((item) => (
                <div key={item.name} className="oc-layout-row">
                  <strong>{item.name}</strong>
                  <button onClick={() => void run("applyTemplate", { name: item.name })}>{t("apply")}</button>
                  <button title={t("export")} aria-label={t("export")} onClick={() => download(item)}>
                    <Download size={15} />
                  </button>
                  <button onClick={() => void run("deleteTemplate", { name: item.name })}>
                    {t("remove")}
                  </button>
                </div>
              ))}
              <form
                className="oc-layout-global"
                onSubmit={(e) => {
                  e.preventDefault();
                  const fields = new FormData(e.currentTarget);
                  const steps = Array.from(fields.entries())
                    .filter(([, v]) => !!v)
                    .map(([property, value]) => ({ target, property, value: String(value) }));
                  if (steps.length) void run("apply", { plan: { steps } });
                }}
              >
                <label>
                  {t("scope")}
                  <select value={target} onChange={(e) => setTarget(e.target.value)}>
                    <option value="all">{t("all")}</option>
                    <option value="body">{t("body")}</option>
                    <option value="heading">{t("heading")}</option>
                    {[1, 2, 3, 4, 5, 6].map((i) => (
                      <option key={i} value={"h" + i}>
                        {t("heading")} {i}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {t("font")}
                  <input name="fontFamily" maxLength={80} placeholder="Arial" />
                </label>
                <label>
                  {t("size")}
                  <input name="fontSize" type="number" step=".01" min="1" max="300" placeholder="16" />
                </label>
                <label>
                  {t("leading")}
                  <input name="leading" placeholder="1.5 / 18pt" />
                </label>
                <button type="submit">{t("apply")}</button>
              </form>
            </>
          )}
          {mode === "inspect" && (
            <>
              <p>{t("checkHint")}</p>
              <div className="oc-layout-row">
                <button className="primary" onClick={() => void run("inspect")}>
                  {t("scan")}
                </button>
                <button
                  onClick={() => void run("repair")}
                  disabled={!issues?.some((x) => Object.keys(x.fix).length)}
                >
                  <WandSparkles size={15} />
                  {t("fix")}
                </button>
              </div>
              {issues && !issues.length && <p>{t("clean")}</p>}
              {issues?.map((i, k) => (
                <div className="oc-layout-row" key={k}>
                  <span>
                    {t(i.code === "heading" ? "keepHeading" : i.code)} ·{" "}
                    {Object.keys(i.fix).length ? t("auto") : t("review")}
                  </span>
                  {i.index >= 0 && (
                    <button onClick={() => jump(i.index)}>
                      {t("locate")} {i.index + 1}
                    </button>
                  )}
                </div>
              ))}
            </>
          )}
        </fieldset>
        <p role="status">{busy ? t("busy") : message}</p>
        <small>{t("aiHint")}</small>
      </div>
    </Panel>
  );
}

export function Panel({
  title,
  close,
  children,
  wide = false,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const d = ref.current!;
    d.showModal();
    return () => d.close();
  }, []);
  return (
    <dialog
      className={"oc-author-dialog" + (wide ? " oc-wide" : "")}
      aria-label={title}
      ref={ref}
      onCancel={close}
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div className="oc-panel-inner">
        <header>
          <strong>{title}</strong>
          <button type="button" aria-label="Close" onClick={close}>
            <X size={17} />
          </button>
        </header>
        {children}
      </div>
    </dialog>
  );
}

const messages = {
  layout: "Layout",
  section: "Sections",
  styles: "Styles & templates",
  inspect: "Layout check",
  sectionHint:
    "Start a section at this block. Its columns continue up to the next section. Select blocks to span all columns.",
  one: "One column from here",
  two: "Two columns from here",
  inherit: "Clear layout overrides",
  span: "Span columns",
  breakColumn: "Column break before",
  breakPage: "Page break before",
  gap: "Column gap (mm)",
  setGap: "Set gap",
  stylesHint:
    "Templates capture page layout and the first example of body text and each heading level. Export a template to reuse it. Set styles by type below.",
  name: "Template name",
  save: "Save template",
  import: "Import template",
  export: "Export template",
  apply: "Apply",
  remove: "Remove template",
  scope: "Apply to",
  all: "All text",
  body: "Body text",
  heading: "Heading",
  font: "Font",
  size: "Size (px)",
  leading: "Line spacing",
  checkHint: "Check clipping, overlap and page flow. Verify final breaks in Print preview after fixing.",
  scan: "Check document",
  fix: "Fix and recheck",
  clean: "No layout issues detected.",
  auto: "Can fix",
  review: "Review",
  locate: "Go to block",
  widows: "Enable widow and orphan control",
  image: "Image exceeds column width",
  table: "Table may exceed column width",
  pageBreak: "Possible blank page",
  break: "Column break in single-column text",
  formula: "Possible formula clipping or overlap",
  overlap: "Clipping or overlap",
  unavailable: "Render check unavailable",
  keepHeading: "Keep heading with next block",
  busy: "Working…",
  changed: "The document changed. Try again.",
  failed: "No changes applied. Check the target, settings or template.",
  applied: "Applied to this document.",
  aiHint: "You can also ask in course chat, e.g. “Set all level 2 headings to 16 pt with 12 pt before.”",
};
function t(k: keyof typeof messages) {
  return messages[k];
}
