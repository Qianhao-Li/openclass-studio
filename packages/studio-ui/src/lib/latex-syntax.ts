const TEXT_ARGUMENT = /\\(?:text(?:bf|it|sf|tt|rm|normal)?|operatorname)\*?\s*\{/g;
const ARROW_LABELS = /\\x(?:left|right|leftright|Left|Right|Leftright)arrow[ \t]*(?:\[([^\[\]{}\\\n]*)\][ \t]*)?\{([^{}\\\n]*)\}/g;
const NON_ASCII_LABEL_LETTER = /[\u00c0-\u024f\u3400-\u9fff]/;
const ROMAN_ARGUMENT = /\\mathrm\s*\{/g;

function latexArgumentSpans(value: string, commands: RegExp) {
  const spans: Array<{ start: number; end: number }> = [];
  for (const match of value.matchAll(commands)) {
    const start = match.index!;
    if (start < (spans.at(-1)?.end ?? 0)) continue;
    let depth = 1;
    let end = start + match[0].length;
    for (; end < value.length && depth; end++) {
      if (value[end] === "\\") { end++; continue; }
      if (value[end] === "{") depth++;
      if (value[end] === "}") depth--;
    }
    if (!depth) spans.push({ start, end });
  }
  return spans;
}

// Roman math can contain nested commands. Skip it only for prose detection.
export function withoutLatexRomanArguments(value: string) {
  let result = value;
  for (const { start, end } of latexArgumentSpans(value, ROMAN_ARGUMENT).reverse()) {
    result = result.slice(0, start) + " " + result.slice(end);
  }
  return result;
}

function literalSpans(value: string, forScan = false) {
  const text = latexArgumentSpans(value, TEXT_ARGUMENT);
  const spans = forScan
    ? text.map(({ start, end }) => ({ start: value.indexOf("{", start) + 1, end: end - 1 }))
    : [...text];
  for (const match of value.matchAll(ARROW_LABELS)) {
    if (text.some(({ start, end }) => start <= match.index! && match.index! < end)) continue;
    for (const [label, delimiter] of [[match[1], "["], [match[2], "{"]]) {
      if (!label || !NON_ASCII_LABEL_LETTER.test(label)) continue;
      const start = match.index! + match[0].indexOf(delimiter) + 1;
      spans.push({ start, end: start + label.length });
    }
  }
  return spans.sort((first, next) => first.start - next.start);
}

export function latexSyntaxMask(value: string, forScan = false) {
  let masked = value;
  for (const { start, end } of literalSpans(value, forScan)) {
    masked = masked.slice(0, start) + " ".repeat(end - start) + masked.slice(end);
  }
  // Preserve offsets and keep unescaped % outside raw formulas. A TeX line
  // break (two backslashes) does not escape a following percent sign.
  return masked.includes("%") ? masked.replace(/\\\\|\\%/g, token => token === "\\%" ? "!!" : token) : masked;
}

export function protectLatexText(value: string) {
  const originals: string[] = [];
  let text = value;
  for (const { start, end } of literalSpans(value).reverse()) {
    const key = `\\text{\uE300${originals.length}\uE301}`;
    originals.push(value.slice(start, end));
    text = text.slice(0, start) + key + text.slice(end);
  }
  return { text, restore: (latex: string) => latex.replace(/\\text\{\uE300(\d+)\uE301\}/g, (_, index: string) => originals[Number(index)]) };
}

export function balancedLatexBraces(value: string) {
  let depth = 0;
  for (let i = 0; i < value.length; i++) {
    if (value[i] === "\\") { i++; continue; }
    if (value[i] === "{") depth++;
    if (value[i] === "}" && --depth < 0) return false;
  }
  return depth === 0;
}

const FORMULA_CHAR = /[A-Za-z0-9α-ωΑ-Ω\\_{}\[\]^()!+\-−*/=#<>≤≥≈≠±|&';→←∞·\s.,]/;
const FUNCTIONS = new Set(["lim", "sin", "cos", "tan", "ln", "log", "sqrt", "exp"]);

export function rawLatexBounds(value: string, index: number, length: number) {
  const masked = latexSyntaxMask(value, true);
  if (!masked.slice(index, index + length).trim()) return null;
  let start = index;
  let end = index + length;
  while (start > 0 && FORMULA_CHAR.test(masked[start - 1])) start--;
  while (end < masked.length && FORMULA_CHAR.test(masked[end])) end++;
  // Filesystem paths must not become formulas when scanning TeX commands.
  if (/[A-Za-z]:\\|\\\\[A-Za-z]+\\/.test(value.slice(Math.max(0, start - 2), end))) return null;
  let depth = 0;
  let prefix = start;
  const tokens = /\\[A-Za-z]+|[{}]|[A-Za-z]+/g;
  for (const token of masked.slice(start, end).matchAll(tokens)) {
    const word = token[0];
    if (word === "{") { depth++; continue; }
    if (word === "}") { depth--; continue; }
    if (depth || word.startsWith("\\") || word.length === 1 || /^[A-Z]+$/.test(word) || FUNCTIONS.has(word)) continue;
    const at = start + token.index!;
    if (/\d/.test(masked[at - 1] ?? "")) continue;
    if (at < index) prefix = at + word.length;
    else { end = at; break; }
  }
  start = prefix;
  while (start < end && /\s/.test(value[start])) start++;
  while (end > start && /[\s.,，。；;:：]/.test(value[end - 1])) end--;
  if (start >= end || !balancedLatexBraces(value.slice(start, end))) return null;
  return { start, end };
}
