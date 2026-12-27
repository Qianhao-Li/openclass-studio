"use client";
import Link from "next/link";
import { useMemo, useState, useRef } from "react";
import { createSpecStreamCompiler, createStateStore, type Spec } from "@json-render/core";
import {
  ArrowRight,
  Check,
  ChevronRight,
  Code2,
  Copy,
  ListPlus,
  RotateCcw,
  Shapes,
  SlidersHorizontal,
} from "lucide-react";
import { Composition } from "./renderer";
import { examples } from "./examples";
import { validateComposition } from "./validate";
import { translateFor, type Example, type Language } from "./builder";
import s from "./lab.module.css";

function Workbench({ item, lang }: { item: Example; lang: Language }) {
  const t = translateFor(lang);
  const [current, set] = useState(item.spec);
  const [draft, edit] = useState(JSON.stringify(item.spec, null, 2));
  const [error, report] = useState("");
  const [copied, mark] = useState(false);
  const [rev, reset] = useState(0);
  const [store, replace] = useState(() => createStateStore(structuredClone(item.spec.state ?? {})));
  const field = useRef<HTMLTextAreaElement>(null);
  const title = t("组件数据", "Component data", "Données du composant");
  const appended = Object.hasOwn(current.elements, "extraNote");
  function commit(next: Spec) {
    set(next);
    edit(JSON.stringify(next, null, 2));
    report("");
    mark(false);
    replace(createStateStore(structuredClone(next.state ?? {})));
    reset((n) => n + 1);
  }
  function apply() {
    try {
      commit(validateComposition(JSON.parse(draft)));
    } catch (e) {
      report(
        t(
          "请检查组件数据。上一次预览已保留。",
          "Check the data. The last preview is preserved.",
          "Vérifiez les données. Dernier aperçu conservé.",
        ) +
          " " +
          (e instanceof Error ? e.message.slice(0, 210) : ""),
      );
    }
  }
  function append() {
    if (appended || current.elements[current.root].type !== "OCStack") return;
    const compiler = createSpecStreamCompiler<Spec>(structuredClone(current));
    const root = current.elements[current.root];
    const lines = [
      {
        op: "add",
        path: "/elements/extraNote",
        value: {
          type: "OCNote",
          props: {
            text: t(
              "已追加说明，原有控件保留当前读数。",
              "Note added. The controls retained their values.",
              "Note ajoutée, les valeurs sont conservées.",
            ),
          },
        },
      },
      {
        op: "add",
        path: "/elements/" + current.root + "/children",
        value: [...(root.children ?? []), "extraNote"],
      },
    ];
    try {
      for (const part of lines) compiler.push(JSON.stringify(part) + "\n");
      const next = validateComposition(compiler.getResult());
      set(next);
      edit(JSON.stringify(next, null, 2));
      report("");
      mark(false);
    } catch (e) {
      report(String(e).slice(0, 210));
    }
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(draft);
      mark(true);
    } catch {
      field.current?.focus();
      field.current?.select();
      report(t("已选中，请手动复制。", "Selection ready. Copy manually.", "Sélection prête à copier."));
    }
  }
  return (
    <div className={s.work}>
      <div className={s.paper}>
        <div className={s.toolbar}>
          <span>
            <i />
            {t("实时预览", "Live preview", "Aperçu interactif")}
          </span>
          <button
            type="button"
            disabled={
              appended ||
              current.elements[current.root].type !== "OCStack" ||
              draft !== JSON.stringify(current, null, 2)
            }
            onClick={append}
          >
            <ListPlus size={16} />
            {appended ? t("已追加", "Added", "Ajoutée") : t("追加一段", "Append note", "Ajouter une note")}
          </button>
          <button type="button" onClick={() => commit(item.spec)}>
            <RotateCcw size={15} />
            {t("还原示例", "Restore example", "Restaurer")}
          </button>
        </div>
        <div className={s.preview} data-composition={item.id}>
          <Composition key={rev} document={current} description={item.description} store={store} />
        </div>
      </div>
      <details className={s.editor} onToggle={() => mark(false)}>
        <summary>
          <Code2 size={17} />
          {title}
          <ChevronRight size={16} />
        </summary>
        <p>
          {t(
            "修改后点「更新预览」。这里的改动仅保留在当前示例中，切换前可复制数据。",
            "Edits stay here until you switch examples. Copy the data to keep them.",
            "Modifiez puis actualisez. Copiez les données avant de changer d’exemple.",
          )}
        </p>
        <textarea
          aria-label={title}
          ref={field}
          value={draft}
          spellCheck={false}
          onChange={(e) => {
            edit(e.target.value);
            mark(false);
          }}
        />
        {error && (
          <div className={s.error} role="alert">
            {error}
          </div>
        )}
        <div className={s.actions}>
          <button type="button" onClick={copy}>
            {copied ? <Check size={16} /> : <Copy size={16} />}
            {copied ? t("已复制", "Copied", "Copié") : t("复制数据", "Copy data", "Copier")}
          </button>
          <button type="button" onClick={apply}>
            <SlidersHorizontal size={15} />
            {t("更新预览", "Apply preview", "Actualiser")}
          </button>
        </div>
      </details>
    </div>
  );
}
export default function VisualLab({
  lang,
  initial = "routes",
  studio = "/studio",
  instructions,
}: {
  lang: Language;
  initial?: string;
  studio?: string;
  instructions?: string;
}) {
  const t = translateFor(lang);
  const samples = useMemo(() => examples(lang), [lang]);
  const [id, select] = useState(initial);
  const item = samples.find((v) => v.id === id) ?? samples[4];
  return (
    <div className={s.lab}>
      <header>
        <Link href="/" prefetch={false} className={s.brand}>
          <Shapes size={28} />
          OpenClass
        </Link>
        <span>{t("板书示例", "Board examples", "Exemples")}</span>
        <Link className={s.studio} prefetch={false} href={studio}>
          {t("打开工作台", "Open workspace", "Ouvrir l’atelier")}
          <ArrowRight size={16} />
        </Link>
      </header>
      <main>
        <aside>
          <h1>{t("交互板书", "Interactive board", "Tableau interactif")}</h1>
          <nav aria-label={t("示例", "Examples", "Exemples")}>
            {samples.map((sample, i) => (
              <button
                type="button"
                key={sample.id}
                data-example={sample.id}
                aria-pressed={item.id === sample.id}
                onClick={() => {
                  select(sample.id);
                  window.history.replaceState(null, "", location.pathname + "?example=" + sample.id);
                }}
              >
                <span>{String(i + 1).padStart(2, "0")}</span>
                {sample.name}
                <ChevronRight size={15} />
              </button>
            ))}
          </nav>
          <p>
            {instructions ??
              t(
                "在可编辑的板书中打开「插入 → 插入可视化」，从教学示例里选择同名内容，或粘贴修改后的 json-render 数据。",
                "On an editable board, choose Insert → Insert visualization. Pick the example or paste your edited json-render data.",
                "Dans un tableau modifiable, ouvrez Insertion → Visualisation pour choisir un exemple ou coller les données json-render.",
              )}
          </p>
        </aside>
        <Workbench item={item} key={item.id + lang} lang={lang} />
      </main>
    </div>
  );
}
