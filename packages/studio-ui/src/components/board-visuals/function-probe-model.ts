import { compileExpression } from "./math-expression";
import { object } from "./types";

export type ProbeCurve = { label: string; evaluate: (x: number) => number };
export type CurveProbe = {
  min: number;
  max: number;
  step: number;
  initial: number;
  digits: number;
  curves: ProbeCurve[];
  difference?: ProbeCurve;
};

const coordinate =
  /^(?:x|横坐标\s*[xｘ]?|自变量\s*[xｘ]?|x\s*坐标|x[- ]coordinate|(?:abscisse|abscissa)(?:\s+x)?)$/i;
const ordinate =
  /[a-z]\s*[（(]\s*x\s*[)）]|纵坐标|函数值|^y$|ordinate|ordonnée/i;
const delta = /差值|纵坐标[之的]?差|两者[之的]?差|difference|écart/i;

function stripOuter(text: string) {
  while (text.startsWith("(") && text.endsWith(")")) {
    let depth = 0,
      wrapped = true;
    for (let i = 0; i < text.length - 1; i++) {
      depth += text[i] === "(" ? 1 : text[i] === ")" ? -1 : 0;
      if (depth === 0) {
        wrapped = false;
        break;
      }
    }
    if (!wrapped) break;
    text = text.slice(1, -1);
  }
  return text;
}

function differenceTerms(formula: string): [string, string] | undefined {
  const text = stripOuter(formula);
  let depth = 0,
    last = -1;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (ch === "(") depth++;
    if (ch === ")") depth--;
    if (depth === 0 && "?<>=:".includes(ch)) return;
    if (
      depth === 0 &&
      i > 0 &&
      (ch === "+" || ch === "-") &&
      !/[+*/(^,:=<>-]/.test(text[i - 1]) &&
      !/[0-9.][eE]$/.test(text.slice(0, i))
    )
      last = i;
  }
  if (depth === 0 && last > 0 && text[last] === "-")
    return [text.slice(0, last), text.slice(last + 1)];
}

// Old courses sometimes make roundoff at known zeros exact. Unwrap only a product
// of simple zero factors, and check equality at every point where its guard changes the result.
function comparableTerms(expression: string, min: number, max: number) {
  let text = stripOuter(
    expression.replace(/\s+/g, "").replace(/[−–]/g, "-").replace(/[×·]/g, "*"),
  );
  const roots: number[] = [];
  if (text.includes("?")) {
    const guard = /^(.+)==0\?0:(.+)$/.exec(text);
    if (!guard) return;
    for (const raw of stripOuter(guard[1]).split("*")) {
      const factor = /^x(?:([+-])(\d+(?:\.\d+)?))?$/.exec(stripOuter(raw));
      if (!factor || roots.length >= 8) return;
      roots.push(
        factor[1] === "-"
          ? Number(factor[2])
          : factor[1] === "+"
            ? -Number(factor[2])
            : 0,
      );
    }
    text = guard[2];
  }
  const terms = differenceTerms(text);
  if (!terms) return;
  const [a, b] = terms.map(compileExpression);
  for (const x of roots.filter((v) => v >= min && v <= max)) {
    const l = a(x),
      r = b(x);
    if (
      !Number.isFinite(l) ||
      !Number.isFinite(r) ||
      Math.abs(l - r) > 1e-11 * Math.max(1, Math.abs(l), Math.abs(r))
    )
      return;
  }
  return terms;
}

function displayExpression(value: string) {
  const sub = (n: string) =>
    Array.from(n, (c) => "₀₁₂₃₄₅₆₇₈₉"[Number(c)]).join("");
  return value
    .replace(
      /(?:log|ln)\(x\)\/(?:log|ln)\(([1-9]\d*)\)/g,
      (_, n: string) => "log" + sub(n) + "(x)",
    )
    .replace(/\*/g, "·")
    .replace(/-/g, "−");
}

function curve(expression: unknown, label: unknown): ProbeCurve {
  if (
    typeof expression !== "string" ||
    expression.length > 320 ||
    typeof label !== "string" ||
    !label.trim() ||
    label.length > 160
  )
    throw Error("A plotted curve needs a label and a bounded expression in x");
  return { label, evaluate: compileExpression(expression) };
}

export function functionProbe(payload: unknown): CurveProbe | undefined {
  const data = object(payload),
    input = object(data.input);
  const { min, max, step, initial } = input;
  if (
    data.plot === false ||
    typeof min !== "number" ||
    typeof max !== "number" ||
    typeof step !== "number" ||
    typeof initial !== "number" ||
    ![min, max, step, initial].every(Number.isFinite) ||
    max <= min ||
    !Number.isFinite(max - min) ||
    step <= 0 ||
    initial < min ||
    initial > max ||
    !Array.isArray(data.outputs)
  )
    return;
  const explicit = data.plot !== undefined;
  if (
    !explicit &&
    (typeof input.label !== "string" || !coordinate.test(input.label.trim()))
  )
    return;
  const observable = data.outputs.map(object);
  const traces = observable.filter(
    (out) =>
      !out.range && typeof out.label === "string" && ordinate.test(out.label),
  );
  let curves: ProbeCurve[], difference: ProbeCurve | undefined;
  if (explicit) {
    const plot = object(data.plot);
    if (
      !Array.isArray(plot.curves) ||
      !plot.curves.length ||
      plot.curves.length > 4
    )
      throw Error("Use one to four plotted curves");
    curves = plot.curves.map((v) => {
      const s = object(v);
      return curve(s.expression, s.label);
    });
    if (plot.differenceOutput !== undefined) {
      const index = plot.differenceOutput;
      if (
        curves.length !== 2 ||
        typeof index !== "number" ||
        !Number.isInteger(index) ||
        !observable[index]
      )
        throw Error("A signed gap needs two curves and an existing output");
      difference = curve(observable[index].expression, observable[index].label);
    }
  } else {
    if (
      !traces.length ||
      traces.length > 4 ||
      new Set(traces.map((v) => v.unit || "")).size > 1
    )
      return;
    curves = traces.map((out) => curve(out.expression, out.label));
    if (traces.length === 1 && delta.test(String(traces[0].label))) {
      const terms = comparableTerms(String(traces[0].expression), min, max);
      if (terms) {
        difference = curves[0];
        curves = terms.map((e) => curve(e, "y = " + displayExpression(e)));
      }
    }
  }
  if (explicit && !curves.some((c) => Number.isFinite(c.evaluate(initial))))
    throw Error("The plot needs a finite initial point");
  if (difference) {
    for (const x of [
      initial,
      ...Array.from({ length: 25 }, (_, i) => min + ((max - min) * i) / 24),
    ]) {
      const l = curves[0].evaluate(x),
        r = curves[1].evaluate(x),
        d = difference.evaluate(x);
      if (!Number.isFinite(l) || !Number.isFinite(r)) continue;
      if (
        !Number.isFinite(d) ||
        Math.abs(l - r - d) >
          1e-8 * Math.max(1, Math.abs(l), Math.abs(r), Math.abs(d))
      ) {
        if (explicit)
          throw Error("The signed gap must agree with the declared output");
        return;
      }
    }
  }
  const digits = Number(observable[0]?.digits ?? 3);
  return {
    min,
    max,
    step,
    initial,
    curves,
    difference,
    digits: Number.isInteger(digits) ? Math.min(8, Math.max(2, digits)) : 3,
  };
}

export const probeValue = (v: number, digits: number) =>
  !Number.isFinite(v)
    ? "—"
    : v !== 0 && (Math.abs(v) >= 1e7 || Math.abs(v) < 1e-5)
      ? v.toExponential(2)
      : String(Number(v.toFixed(digits)));

export function sampleCurve(curve: ProbeCurve, min: number, max: number) {
  return Array.from({ length: 321 }, (_, i) => {
    const x = i === 320 ? max : min + ((max - min) * i) / 320;
    return { x, y: curve.evaluate(x) };
  });
}

export function crossings(fn: (x: number) => number, min: number, max: number) {
  const result: number[] = [];
  const add = (x: number) => {
    if (
      Number.isFinite(x) &&
      (!result.length || x - result[result.length - 1] > (max - min) * 1e-5)
    )
      result.push(x);
  };
  let a = min,
    fa = fn(a);
  let nonzero = false;
  for (let i = 0; i <= 320 && result.length < 9; i++) {
    const b = i === 320 ? max : min + ((max - min) * i) / 320,
      fb = fn(b);
    if (Number.isFinite(fb) && fb !== 0) nonzero = true;
    if (Number.isFinite(fb) && fb === 0 && (i === 0 || fa !== 0)) add(b);
    else if (Number.isFinite(fa) && Number.isFinite(fb) && fa * fb < 0) {
      let lo = a,
        hi = b,
        flo = fa;
      for (let j = 0; j < 48; j++) {
        const mid = (lo + hi) / 2,
          f = fn(mid);
        if (!Number.isFinite(f)) break;
        if (f === 0) {
          lo = hi = mid;
          break;
        }
        if (f < 0 === flo < 0) {
          lo = mid;
          flo = f;
        } else hi = mid;
      }
      const x = (lo + hi) / 2;
      if (Math.abs(fn(x)) <= 1e-9 * Math.min(1, Math.abs(fa) + Math.abs(fb)))
        add(x);
    }
    a = b;
    fa = fb;
  }
  return nonzero ? result : [];
}
