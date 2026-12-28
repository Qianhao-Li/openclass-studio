import type { Spec } from "@json-render/core";
import { readMath, type MathSyntax } from "../math-expression";
import { equationLabel, exactSymbol } from "./plot-labels";
import { part } from "./builder";

const group = (s: string) => "\\left(" + s + "\\right)";
const operators: Record<string, string> = { "<=": "\\le ", ">=": "\\ge ", "!=": "\\ne ", "==": "=" };
const functions: Record<string, string> = { log: "ln", asin: "arcsin", acos: "arccos", atan: "arctan" };

// Only the parser's bounded identifiers, numbers and known operators reach TeX.
// Preserve explicit groups, especially around negative bases and nested powers.
const math: MathSyntax<string> = {
  atom(token) {
    if (token === "pi") return "\\pi ";
    if (/^[a-zA-Z]{2,}$/.test(token)) return "\\mathrm{" + token + "}";
    const symbol = exactSymbol(Number(token));
    if (symbol?.startsWith("√")) return "\\sqrt{" + symbol.slice(1) + "}";
    if (symbol) {
      const [top, bottom] = symbol.split("/");
      const numerator = top.replace("π", "\\pi ");
      if (bottom) return "\\frac{" + numerator.trim() + "}{" + bottom + "}";
      return numerator.startsWith("\\pi") ? numerator : group(numerator);
    }
    return token.replace(/^([\d.]+)[eE]([+-]?\d+)$/, "\\left($1\\times 10^{$2}\\right)");
  },
  group,
  sign: (op, a) => op + a,
  call(name, a, b) {
    if (name === "abs") return "\\left|" + a + "\\right|";
    if (name === "sqrt") return "\\sqrt{" + a + "}";
    if (name === "exp") return "e^{" + a + "}";
    if (name === "pow") return (/^([a-zA-Z]|\d+)$/.test(a) ? a : group(a)) + "^{" + b + "}";
    return "\\" + (functions[name] ?? name) + group(b === undefined ? a : a + "," + b);
  },
  operation(op, a, b) {
    if (op === "/") return "\\frac{" + a + "}{" + b + "}";
    if (op === "^") return (a.includes("^") && !a.endsWith("\\right)") ? group(a) : a) + "^{" + b + "}";
    if (op === "*") {
      const juxtapose = /^[a-zA-Z]|^\\(?:left|sqrt|pi|sin|cos|tan|ln)/.test(b);
      return a + (juxtapose ? " " : "\\cdot ") + (/^[+-]/.test(b) ? group(b) : b);
    }
    return a + (operators[op] ?? op) + (/^[+-]/.test(b) ? group(b) : b);
  },
  condition: (test, yes, no) => "\\operatorname{if}" + group(test + "," + yes + "," + no),
};

export function plotEquation(source: string, parameters: Record<string, unknown>) {
  const tex = "y=" + readMath(source, { ...parameters, x: true }, math);
  return tex.length <= 4000 ? part("Math", { tex, display: true }) : part("Text", { text: equationLabel(source) });
}

// A saved chart carries its own renderer. Adapt only the generated caption of
// the old recipe in the frame, never an authored label or the stored artifact.
export function readablePlot(payload: { root?: unknown; elements?: unknown }) {
  const els = payload.elements as Spec["elements"] | undefined;
  const source = els?.curve?.props?.formula;
  const caption = els?.formula?.props?.text;
  if (
    payload.root !== "root" || els?.root?.type !== "OCStack" ||
    els.formula?.type !== "OCText" || els.curve?.type !== "OCCurve" ||
    els.plane?.type !== "OCPlane" || els.graph?.type !== "OCGroup" ||
    !Array.isArray(els.graph.children) || !els.graph.children.includes("curve") ||
    !Array.isArray(els.root.children) || !els.root.children.includes("formula") ||
    typeof source !== "string" || source.length > 320 ||
    (caption !== "y = " + source && caption !== equationLabel(source)) ||
    els.plane.props?.label !== caption || els.formula.props.color !== undefined
  ) return payload;
  try {
    const formula = plotEquation(source, (els.curve.props.parameters ?? {}) as Record<string, unknown>);
    return { ...payload, elements: { ...els, formula: { ...els.formula, ...formula } } };
  } catch {
    // A different expression dialect must still be readable by its original runtime.
    return payload;
  }
}
