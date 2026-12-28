/** Data-shaped author input. Only ordinary OC elements are retained in the lesson. */
import type { Spec } from "@json-render/core";
import { z } from "zod/v4";
import { compileCalculation } from "../math-expression";
import { part, read, bind, row, stack } from "./builder";
import { validateComposition } from "./validate";
import { equationLabel, pointLabel } from "./plot-labels";
import { plotEquation } from "./plot-equation";

const text = z.string().trim().min(1).max(200);
const num = z.number().min(-1e9).max(1e9);
const domain = z.tuple([num, num]).refine(([a, b]) => b > a && b - a >= 1e-9, "Use increasing bounds");
const parameter = z.strictObject({
  name: z
    .string()
    .regex(/^[A-Za-z]{1,24}$/)
    .refine((s) => !["x", "pi", "e", "constructor", "prototype"].includes(s)),
  label: text.optional(),
  initial: num,
  min: num,
  max: num,
  step: num.positive().max(4096),
});
const curve = z.strictObject({
  kind: z.literal("curve"),
  formula: text,
  x: domain,
  y: domain,
  parameters: z.array(parameter).max(8).default([]),
  marks: z.array(num).max(16).default([]),
});
const tree = z.strictObject({
  kind: z.literal("tree"),
  nodes: z
    .array(
      z.strictObject({
        id: text,
        label: text.optional(),
        left: text.nullish(),
        right: text.nullish(),
      }),
    )
    .min(1)
    .max(128),
});
const wave = z.strictObject({
  kind: z.literal("wave"),
  formula: text,
  x: domain,
  y: domain,
  duration: num.positive().max(4096),
});
const bars = z.strictObject({
  kind: z.literal("bars"),
  unit: text.optional(),
  rows: z
    .array(
      z.strictObject({
        label: text,
        value: num,
      }),
    )
    .min(1)
    .max(80),
});

function plot(data: z.infer<typeof curve>, title: string): Spec {
  const { x, y, parameters, marks } = data;
  const formula = data.formula.replace(/^y\s*=\s*/, "");
  const vars: Record<string, number> = {};
  for (const { name, min, max, step, initial } of parameters) {
    if (
      Object.hasOwn(vars, name) ||
      max <= min ||
      initial < min ||
      initial > max ||
      step > max - min ||
      Math.abs((initial - min) / step - Math.round((initial - min) / step)) > 1e-6
    )
      throw Error("Check parameter name, bounds, initial value and step for " + name);
    vars[name] = initial;
  }
  const evaluate = compileCalculation(formula, ["x", ...Object.keys(vars)]);
  const test = (u: number) => evaluate({ ...vars, x: u });
  const width = 352,
    height = 212;
  const px = (u: number) => (width * (u - x[0])) / (x[1] - x[0]);
  const py = (v: number) => (height * (y[1] - v)) / (y[1] - y[0]);
  const samples = Array.from({ length: 321 }, (_, i) => x[0] + ((x[1] - x[0]) * i) / 320);
  const values = samples.map(test);
  if (!values.some((v) => v >= y[0] && v <= y[1])) throw Error("No finite curve in the supplied bounds");
  for (const p of parameters) {
    if (
      !samples.some((u, i) =>
        [p.min, p.max, (p.min + p.max) / 2].some((v) => {
          const other = evaluate({ ...vars, [p.name]: v, x: u });
          return Number.isFinite(values[i]) && Number.isFinite(other) && Math.abs(values[i] - other) > 1e-9;
        }),
      )
    )
      throw Error("No curve response to " + p.name);
  }
  const layers: string[] = [];
  const children = ["heading", "formula", "plane"];
  const elements: Spec["elements"] = {
    heading: part("Heading", { text: title }),
    formula: plotEquation(formula, vars),
    plane: part("Plane", { label: equationLabel(formula), width: width + 64, height: height + 44 }, ["graph"]),
    graph: part("Group", { at: [40, 12] }, layers),
  };
  function add(id: string, el: Spec["elements"][string]) {
    elements[id] = el;
    layers.push(id);
  }
  for (const horizontal of [true, false]) {
    const [lo, hi] = horizontal ? x : y;
    const base = 10 ** Math.floor(Math.log10((hi - lo) / 5));
    const stride = base * ([1, 2, 5, 10].find((f) => f * base >= (hi - lo) / 6) ?? 10);
    const axis = horizontal ? "x" : "y";
    const first = Math.ceil(lo / stride - 1e-9);
    for (let i = 0; i < 9; i++) {
      const v = Number(((first + i) * stride).toPrecision(11));
      if (v > hi + stride * 1e-9) break;
      const u = horizontal ? px(v) : py(v);
      add(
        axis + "grid" + i,
        part("Line", {
          from: horizontal ? [u, 0] : [0, u],
          to: horizontal ? [u, height] : [width, u],
          color: v === 0 ? "ink" : "muted",
          alpha: v === 0 ? 0.83 : 0.21,
          weight: v === 0 ? 1.3 : 1,
        }),
      );
      add(
        axis + "tick" + i,
        part("Annotation", {
          at: horizontal ? [u, height + 15] : [-6, u],
          align: horizontal ? "middle" : "end",
          text: String(v),
          size: 11,
        }),
      );
    }
    add(
      axis + "label",
      part("Annotation", {
        at: horizontal
          ? [width + 12, Math.min(height, Math.max(py(0), 0))]
          : [Math.max(0, Math.min(px(0), width)), -5],
        text: axis,
        size: 12,
      }),
    );
  }
  add(
    "curve",
    part("Curve", {
      x,
      y,
      width,
      height,
      formula,
      steps: 320,
      weight: 2.6,
      color: "teal",
      parameters: Object.fromEntries(parameters.map((p) => [p.name, read(p.name)])),
    }),
  );
  if (parameters.length && marks.length)
    throw Error("Use marks only for fixed curves. Omit fixed points on variable graphs.");
  marks.forEach((u, i) => {
    const v = test(u);
    if (!Number.isFinite(v) || u < x[0] || u > x[1] || v < y[0] || v > y[1])
      throw Error("Marked point outside view");
    add("point" + i, part("Point", { at: [px(u), py(v)], r: 4, color: "amber" }));
    children.push("value" + i);
    elements["value" + i] = part("Text", { text: pointLabel(u, v, test) });
  });
  parameters.forEach(({ name, label, min, max, step }, i) => {
    const k = "p" + i;
    children.push(k + "row", k + "slider");
    elements[k + "row"] = row([k + "label", k + "value"]);
    elements[k + "label"] = part("Label", { text: label ?? name });
    elements[k + "value"] = part("Value", { value: read(name) });
    elements[k + "slider"] = part("Slider", { label: label ?? name, min, max, step, value: bind(name) });
  });
  elements.root = stack(children);
  return { root: "root", elements, state: vars };
}

// Fit the corners of a wrapped label inside its node. A long root label
// should not force a simple two-way comparison off a phone screen.
function treeLabel(text: string) {
  const lines = [""];
  let width = 0, max = 0;
  for (const c of text.trim().replace(/\s+/g, " ")) {
    const w = c.codePointAt(0)! > 255 ? 13 : 8;
    if (width + w > 64) {
      lines.push("");
      width = 0;
    }
    lines[lines.length - 1] += c;
    width += w;
    max = Math.max(max, width);
  }
  return { label: lines.join("\n"), radius: Math.ceil(Math.hypot(max / 2, lines.length * 7.5) + 5) };
}

/** A compact contour layout preserves the left/right slot even for unary parents. */
function binary(data: z.infer<typeof tree>, title: string): Spec {
  const byId = new Map(data.nodes.map((n) => [n.id, n]));
  if (byId.size !== data.nodes.length) throw Error("Duplicate node id");
  const parents = new Set<string>();
  for (const n of data.nodes)
    for (const c of [n.left, n.right]) {
      if (c == null) continue;
      if (!byId.has(c) || parents.has(c)) throw Error("Unknown child or multiple parents: " + c);
      parents.add(c);
    }
  const roots = data.nodes.filter((n) => !parents.has(n.id));
  if (roots.length !== 1) throw Error("Expected a single rooted binary tree");
  type Layout = { coords: [string, number, number][]; left: number[]; right: number[] };
  function visit(id: string): Layout {
    const n = byId.get(id)!;
    const l = n.left ? visit(n.left) : null,
      r = n.right ? visit(n.right) : null;
    let shift = 0.55;
    if (l && r) {
      for (let d = 0; d < Math.min(l.right.length, r.left.length); d++)
        shift = Math.max(shift, (l.right[d] - r.left[d] + 1) / 2);
    }
    const res: Layout = { coords: [[id, 0, 0]], left: [0], right: [0] };
    for (const subtree of [l, r]) {
      if (!subtree) continue;
      const dx = subtree === l ? -shift : shift;
      for (const [key, u, d] of subtree.coords) {
        res.coords.push([key, u + dx, d + 1]);
        res.left[d + 1] = Math.min(res.left[d + 1] ?? Infinity, u + dx);
        res.right[d + 1] = Math.max(res.right[d + 1] ?? -Infinity, u + dx);
      }
    }
    return res;
  }
  const layout = visit(roots[0].id);
  if (layout.coords.length !== byId.size) throw Error("Unreachable cycle");
  const min = Math.min(...layout.left),
    span = Math.max(...layout.right) - min;
  const labels = data.nodes.map((n) => treeLabel(n.label ?? n.id));
  const radius = Math.max(16, ...labels.map((n) => n.radius));
  if (radius > 118) throw Error("Use short node labels and describe long names beside the diagram");
  const step = 2 * radius + 14,
    dy = 2 * radius + 29;
  const w = step * (span + 1),
    h = dy * layout.left.length;
  const factor = Math.min(1, 4000 / w, 4000 / h);
  if (factor < 0.75) throw Error("Split this tree into smaller subtrees to keep node labels legible");
  const coords = new Map(layout.coords.map(([id, u, d]) => [id, [(u - min + 0.5) * step, (d + 0.5) * dy]]));
  const nodes: string[] = [],
    edges: string[] = [];
  const elements: Spec["elements"] = {
    root: stack(["heading", "viewport"]),
    viewport: part("Scroll", { label: title, height: 520 }, [w <= 360 ? "plane" : "rail"]),
    ...(w > 360 ? { rail: part("Rail", { label: title }, ["plane"]) } : {}),
    heading: part("Heading", { text: title }),
    plane: part("Plane", { label: title, width: Math.max(230, w * factor), height: h * factor }, ["tree"]),
    tree: part("Group", { at: [Math.max(0, (230 - w * factor) / 2), 0], scale: factor }, ["links", "nodes"]),
    nodes: part("Layer", {}, nodes),
    links: part("Layer", {}, edges),
  };
  for (const [i, n] of data.nodes.entries()) {
    const at = coords.get(n.id);
    elements["n" + i] = part("Node", { label: labels[i].label, at, radius });
    nodes.push("n" + i);
    for (const child of [n.left, n.right])
      if (child) {
        const key = "e" + edges.length;
        elements[key] = part("Edge", { from: at, to: coords.get(child), trim: radius + 1, color: "muted" });
        edges.push(key);
      }
  }
  return { root: "root", elements };
}

const words = {
  zh: ["播放", "暂停", "倍速", "进度", "复位"],
  en: ["Play", "Pause", "Speed", "Seek", "Reset"],
  fr: ["Lecture", "Pause", "Vitesse", "Position", "Réinitialiser"],
};
export function compose(data: unknown, title: string, locale: string) {
  const input = data as { kind?: string } | null;
  switch (input?.kind) {
    case "tree":
      return validateComposition(binary(tree.parse(data), title));
    case "curve":
      return validateComposition(plot(curve.parse(data), title));
    case "wave": {
      const { formula, x, y, duration } = wave.parse(data);
      const [play, pause, speed, seek, reset] = locale.startsWith("fr")
        ? words.fr
        : locale.startsWith("zh")
          ? words.zh
          : words.en;
      const f = compileCalculation(formula, ["x", "t"]);
      const sample = Array.from({ length: 41 }, (_, i) => x[0] + ((x[1] - x[0]) * i) / 40);
      if (
        !sample.some((u) =>
          [0.27, 0.53, 0.84].some((p) => {
            const a = f({ x: u, t: 0 }),
              b = f({ x: u, t: p * duration });
            return (
              Number.isFinite(a) &&
              Number.isFinite(b) &&
              Math.abs(a - b) > 1e-9 &&
              Math.max(a, b) >= y[0] &&
              Math.min(a, b) <= y[1]
            );
          }),
        )
      )
        throw Error("Expected a visible wave that varies over time");
      return validateComposition({
        root: "root",
        elements: {
          root: stack(["heading", "motion"]),
          heading: part("Heading", { text: title }),
          motion: part("Wave", {
            label: title,
            formula,
            x,
            y,
            duration,
            labels: { play, pause, speed, seek, reset },
          }),
        },
      });
    }
    case "bars": {
      const { rows, unit } = bars.parse(data);
      const min = Math.min(0, ...rows.map((r) => r.value)),
        max = Math.max(0, ...rows.map((r) => r.value));
      if (min === max) throw Error("No magnitude difference, use a table");
      return validateComposition({
        root: "root",
        elements: {
          root: stack(["heading", ...rows.map((_, i) => "item" + i)]),
          heading: part("Heading", { text: title }),
          ...Object.fromEntries(
            rows.map((r, i) => [
              "item" + i,
              part("ComparisonBar", { ...r, min, max, ...(unit ? { unit } : {}) }),
            ]),
          ),
        },
      });
    }
    default:
      return validateComposition(data);
  }
}
