import katex from "katex";
import { compileCalculation } from "../../components/board-visuals/math-expression";

type Tex = {
  type: string;
  text?: string;
  name?: string;
  family?: string;
  body?: Tex[] | Tex;
  base?: Tex;
  sup?: Tex;
  sub?: Tex;
  numer?: Tex;
  denom?: Tex;
  index?: Tex;
  left?: string;
  right?: string;
  hasBarLine?: boolean;
};
const functions = new Set([
  "sin",
  "cos",
  "tan",
  "asin",
  "acos",
  "atan",
  "ln",
  "log",
  "exp",
  "sqrt",
  "abs",
]);
const unsupported = () => {
  throw new Error("Unsupported explicit function");
};
function nodes(n?: Tex | Tex[]): Tex[] {
  return Array.isArray(n) ? n : n ? [n] : [];
}

// KaTeX owns TeX syntax. Translate only numerical operations with a matching
// JessieCode meaning; other formulas keep their normal editing and chat actions.
function arithmetic(input: Tex[]): string {
  let text = "",
    previous = "";
  function emit(token: string, kind: string) {
    if (
      ["value", "number", "close"].includes(previous) &&
      ["value", "number", "open", "fn"].includes(kind) &&
      !(previous === "number" && kind === "number")
    )
      text += "*";
    text += token;
    previous = kind;
  }
  for (let i = 0; i < input.length; i++) {
    const n = input[i],
      t = n.text ?? "";
    if (n.type === "spacing") continue;
    if (n.type === "op" && functions.has((n.name ?? "").slice(1))) {
      const fn = n.name!.slice(1);
      emit(fn, "fn");
      const arg = input[i + 1];
      if (arg && arg.type !== "leftright" && arg.family !== "open") {
        emit("(" + arithmetic([arg]) + ")", "value");
        i++;
      }
    } else if (n.type === "ordgroup")
      emit("(" + arithmetic(nodes(n.body)) + ")", "value");
    else if (
      n.type === "genfrac" &&
      n.numer &&
      n.denom &&
      n.hasBarLine !== false
    )
      emit(
        "((" + arithmetic([n.numer]) + ")/(" + arithmetic([n.denom]) + "))",
        "value",
      );
    else if (n.type === "sqrt" && n.body) {
      const arg = arithmetic(nodes(n.body));
      emit(
        n.index
          ? "((" + arg + ")^(1/(" + arithmetic([n.index]) + ")))"
          : "sqrt(" + arg + ")",
        "value",
      );
    } else if (n.type === "supsub" && n.base && n.sup && !n.sub)
      emit(
        "((" + arithmetic([n.base]) + ")^(" + arithmetic([n.sup]) + "))",
        "value",
      );
    else if (n.type === "leftright" && n.left === "(" && n.right === ")")
      emit("(" + arithmetic(nodes(n.body)) + ")", "value");
    else if (
      n.type === "leftright" &&
      ["|", "\\lvert", "\\vert"].includes(n.left ?? "") &&
      ["|", "\\rvert", "\\vert"].includes(n.right ?? "")
    )
      emit("abs(" + arithmetic(nodes(n.body)) + ")", "value");
    else if (n.type === "atom" && t === "(") emit(t, "open");
    else if (n.type === "atom" && t === ")") emit(t, "close");
    else if (
      ["atom", "textord", "mathord"].includes(n.type) &&
      ["+", "-", "−", "/", "*", "\\cdot", "\\times", "\\div"].includes(t)
    )
      emit(
        (
          { "−": "-", "\\cdot": "*", "\\times": "*", "\\div": "/" } as Record<
            string,
            string
          >
        )[t] ?? t,
        "op",
      );
    else if (n.type === "textord" && /^[0-9.]$/.test(t)) emit(t, "number");
    else if (n.type === "mathord" && ["x", "y", "e", "\\pi", "π"].includes(t))
      emit(t === "e" ? "EULER" : t === "\\pi" || t === "π" ? "PI" : t, "value");
    else unsupported();
  }
  return text;
}
export type BaseEquation = {
  latex: string;
  dimension: "2d" | "3d";
  expression: string;
  sample: number[];
  value: number;
  bounds: [number, number];
};
const cached = new Map<string, BaseEquation | null>();
export function selectedEquation(latex: string): BaseEquation | null {
  if (cached.has(latex)) return cached.get(latex)!;
  let result: BaseEquation | null = null;
  try {
    if (!latex || latex.length > 512) unsupported();
    const tree = (
      katex as unknown as { __parse(s: string, options: object): Tex[] }
    )
      .__parse(latex, { trust: false, maxExpand: 200 })
      .filter((n) => n.type !== "spacing");
    const equal = tree.findIndex((n) => n.family === "rel" && n.text === "=");
    if (equal < 1) unsupported();
    const left = tree.slice(0, equal);
    if (left.some((n) => !["mathord", "atom"].includes(n.type) || !n.text))
      unsupported();
    const lhs = left.map((n) => n.text).join("");
    const dim =
      lhs === "z" || /^[a-zA-Z]\(x,y\)$/.test(lhs)
        ? "3d"
        : lhs === "y" || /^[a-zA-Z]\(x\)$/.test(lhs)
          ? "2d"
          : unsupported();
    const expr = arithmetic(tree.slice(equal + 1));
    if (!expr || expr.length > 512) unsupported();
    const fn = numericExpression(expr, dim === "3d" ? ["x", "y"] : ["x"]);
    let low = Infinity,
      high = -Infinity,
      sample: number[] | undefined,
      value = 0;
    for (const x of [1, 0, -1, 2, -2, 3, -3])
      for (const y of dim === "3d" ? [2, 0, 1, -1, -2, 3, -3] : [0]) {
        const n = fn({ x, y });
        if (!Number.isFinite(n)) continue;
        if (!sample) {
          sample = dim === "3d" ? [x, y] : [x];
          value = n;
        }
        low = Math.min(low, n);
        high = Math.max(high, n);
      }
    if (sample && Number.isFinite(high - low)) {
      const margin = Math.max(1, (high - low) * 0.1);
      result = {
        latex,
        dimension: dim,
        expression: expr,
        sample,
        value,
        bounds: [Math.min(-3, low - margin), Math.max(3, high + margin)],
      };
    }
  } catch {
    /* An unsupported equation still works in the regular math editor. */
  }
  if (cached.size >= 128) cached.delete(cached.keys().next().value!);
  cached.set(latex, result);
  return result;
}
export function numericExpression(expr: string, names: string[]) {
  return compileCalculation(
    expr.replace(/\bPI\b/g, "pi").replace(/\bEULER\b/g, "e"),
    names,
  );
}

export function basePlotSpec(base: BaseEquation) {
  const spatial = base.dimension === "3d";
  const title = (spatial ? "z = " : "y = ") + base.expression;
  return {
    title: title.slice(0, 180),
    description: title,
    kind: "state",
    dimension: base.dimension,
    controls: [],
    assumptions: [],
    seed: 1,
    goals: [{description: title.slice(0, 400), control_ids: ["view"]}],
    content_model: {
      detail: "compact", scope: title,
      elements: [{id: "graph", label: title.slice(0, 160), rule: title, description: title}],
      stages: [], transitions: [], limitations: [],
      probes: [{id: "sample", covers: ["graph"], reference: "Substitution in the selected equation",
        expectations: [{key: "graph", value: base.value}]}],
    },
    formula_plot: {
      x_range: [-3, 3],
      y_range: spatial ? [-3, 3] : base.bounds,
      z_range: spatial ? base.bounds : null,
      functions: [
        { id: "graph", expression: base.expression, sample_at: base.sample },
      ],
      points: [],
    },
  };
}
