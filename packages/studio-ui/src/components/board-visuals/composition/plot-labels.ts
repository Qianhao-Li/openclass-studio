// Display only. The evaluator, point positions and saved values retain full precision.
export function exactSymbol(value: number) {
  if (!Number.isFinite(value) || value === 0) return;
  const close = (n: number) => Math.abs(n - value) <= Number.EPSILON * Math.abs(value) * 2;
  for (let denominator = 1; denominator <= 24; denominator++) {
    const numerator = Math.round((value * denominator) / Math.PI);
    if (numerator > 0 && numerator <= 48 && close((numerator * Math.PI) / denominator)) {
      return (numerator === 1 ? "" : String(numerator)) + "π" + (denominator === 1 ? "" : "/" + denominator);
    }
  }
  const radicand = Math.round(value * value);
  if (radicand >= 2 && radicand <= 99 && !Number.isInteger(value) && close(Math.sqrt(radicand)))
    return "√" + radicand;
}

function reading(value: number) {
  if (value === 0) return "0";
  const exact = exactSymbol(Math.abs(value));
  if (exact) return (value < 0 ? "−" : "") + exact;
  const short = Number(value.toPrecision(9));
  return (short === value ? "" : "≈") + short;
}

export function pointLabel(x: number, y: number, evaluate: (u: number) => number) {
  // A zero crossing within rounding distance can leave sin(π) ≈ 1e−16.
  // Do not clamp small signals merely because the display axis is large.
  let label = reading(y);
  if (y !== 0 && Math.abs(y) < 1e-14 && x !== 0) {
    const delta = Math.abs(x) * Number.EPSILON * 2;
    const a = evaluate(x - delta), b = evaluate(x + delta);
    if (Number.isFinite(a) && Number.isFinite(b) && Math.sign(a) !== Math.sign(b)) label = "≈0";
  }
  return "(" + reading(x) + ", " + label + ")";
}

export function equationLabel(source: string) {
  // Parenthesize replacements so a divisor or exponent keeps its original scope.
  const text = source.replace(/sqrt\(\d+\)|(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?|[a-zA-Z]+|\*/g, (token) => {
    if (token.startsWith("sqrt(")) return "√" + token.slice(5,-1);
    if (token === "pi") return "π";
    if (token === "*") return " × ";
    const value = Number(token);
    if (!Number.isFinite(value)) return token;
    const pretty = exactSymbol(value);
    if (pretty) return pretty.includes("/") || /^\d/.test(pretty) ? "(" + pretty + ")" : pretty;
    return token;
  });
  const label = "y = " + text;
  return label.length <= 240 ? label : "y = " + source;
}
