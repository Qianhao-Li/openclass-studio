import { formulaOnlyLatex, normalizeLatex, type MathSegment } from "./latex-fragments";

const PLAIN_MATH_RUN = /[A-Za-z0-9α-ωΑ-Ω(][A-Za-z0-9α-ωΑ-Ω()[\]{}_^+\-−*/=<>≤≥≈≠±×÷＋－＝∞.]*/g;
const MATH_FUNCTION = /^(?:sin|cos|tan|ln|log|sqrt|exp)$/;

function normalizeSymbols(value: string) {
  return value.replaceAll("＋", "+").replaceAll("－", "-").replaceAll("−", "-").replaceAll("＝", "=").replaceAll("，", ",");
}

function isPlainMath(value: string) {
  if (!/[A-Za-zα-ωΑ-Ω=<>≤≥≈≠]/.test(value)) return false;
  if (!/[=<>≤≥≈≠+\-*/^_×÷]|[A-Za-z]\(/.test(value) || /[+\-*/=^_]$|\.[A-Za-z]/.test(value)) return false;
  // Unmarked text needs stronger evidence than explicitly delimited LaTeX.
  // This keeps paths, names and ordinary prose out of math mode.
  if ([...value.matchAll(/[A-Za-z]+/g)].some(([word]) => word.length > 1 && !MATH_FUNCTION.test(word))) return false;
  let depth = 0;
  for (const char of value) {
    if (char === "(") depth += 1;
    if (char === ")") depth -= 1;
    if (depth < 0 || depth > 32) return false;
  }
  return depth === 0 && formulaOnlyLatex(value) !== null;
}

type Atom = { latex: string; end: number; grouped?: boolean };

function readAtom(value: string, start: number, withScripts = true): Atom | null {
  let end = start;
  let latex: string;
  let grouped = false;
  if (value[start] === "(") {
    let depth = 1;
    end += 1;
    while (end < value.length && depth > 0) {
      if (value[end] === "(") depth += 1;
      if (value[end] === ")") depth -= 1;
      end += 1;
    }
    if (depth !== 0) return null;
    latex = `(${plainMathLatex(value.slice(start + 1, end - 1))})`;
    grouped = true;
  } else {
    const match = value.slice(start).match(/^(?:sin|cos|tan|ln|log|sqrt|exp)(?![A-Za-z])|^[A-Za-zα-ωΑ-Ω]|^\d+(?:\.\d+)?/);
    if (!match) return null;
    latex = match[0];
    end += match[0].length;
    if (/^[A-Za-zα-ωΑ-Ω]+$/.test(latex) && value[end] === "(") {
      const argument = readAtom(value, end, false);
      if (argument) {
        latex = latex === "sqrt" ? `\\sqrt{${argument.latex.slice(1, -1)}}` : latex + argument.latex;
        end = argument.end;
      }
    }
  }
  while (withScripts && (value[end] === "^" || value[end] === "_")) {
    const marker = value[end];
    const sign = /^[+-]/.test(value[end + 1] ?? "") ? value[end + 1] : "";
    const exponent = readAtom(value, end + 1 + sign.length, false);
    if (!exponent) break;
    latex += `${marker}{${sign}${exponent.grouped ? exponent.latex.slice(1, -1) : exponent.latex}}`;
    end = exponent.end;
    grouped = false;
  }
  return { latex, end, grouped };
}

function plainMathLatex(value: string): string {
  let output = "";
  let cursor = 0;
  while (cursor < value.length) {
    let atom = readAtom(value, cursor);
    if (!atom) {
      output += value[cursor++];
      continue;
    }
    let division = value.slice(atom.end).match(/^\s*\/\s*/);
    while (division) {
      const denominator = readAtom(value, atom.end + division[0].length);
      if (!denominator) break;
      const numeratorText: string = atom.grouped ? atom.latex.slice(1, -1) : atom.latex;
      const denominatorText = denominator.grouped ? denominator.latex.slice(1, -1) : denominator.latex;
      atom = { latex: `\\frac{${numeratorText}}{${denominatorText}}`, end: denominator.end };
      division = value.slice(atom.end).match(/^\s*\/\s*/);
    }
    output += atom.latex;
    cursor = atom.end;
  }
  return output;
}

function normalizePlainMath(value: string) {
  // A named function without parentheses has ambiguous slash precedence;
  // preserve that notation instead of inventing a fraction grouping.
  const latex = /\b(?:sin|cos|tan|ln|log|sqrt|exp)\s/.test(value) ? value : plainMathLatex(value);
  return normalizeLatex(latex.replaceAll("×", "\\times ").replaceAll("÷", "\\div "));
}

export function chatDisplayMath(value: string): { latex: string; label: string; punctuation: string } | null {
  const text = value.trim();
  if (/^(?:\\[([]|\$)/.test(text)) {
    const latex = formulaOnlyLatex(text);
    return latex ? { latex, label: "", punctuation: "" } : null;
  }
  const label = text.match(/^[①-⑳]\s*/)?.[0] ?? "";
  const punctuation = text.match(/[。；;.,]+$/)?.[0] ?? "";
  const body = normalizeSymbols(text.slice(label.length, punctuation ? -punctuation.length : undefined));
  const latex = body.includes("\\") ? formulaOnlyLatex(body) : isPlainMath(body) ? normalizePlainMath(body) : null;
  if (!latex) return null;
  return { latex, label: label.trim(), punctuation };
}

export function chatMathSegments(value: string, explicit: MathSegment[], protectedRuns: MathSegment[] = []): MathSegment[] {
  const protectedMath = [...explicit, ...protectedRuns].sort((a, b) => a.start - b.start);
  let protectedIndex = 0;
  const plain: MathSegment[] = [];
  for (const match of value.matchAll(PLAIN_MATH_RUN)) {
    const start = match.index;
    const raw = match[0].replace(/[.]+$/, "");
    const end = start + raw.length;
    if (/[A-Za-z0-9_\\$/]/.test(value[start - 1] ?? "") || /[A-Za-z0-9_/$]/.test(value[end] ?? "")) continue;
    while (protectedIndex < protectedMath.length && protectedMath[protectedIndex].end <= start) protectedIndex += 1;
    if (protectedIndex < protectedMath.length && end > protectedMath[protectedIndex].start) continue;
    const body = normalizeSymbols(raw);
    if (!/[A-Za-zα-ωΑ-Ω]/.test(body) || !isPlainMath(body)) continue;
    plain.push({ start, end, latex: normalizePlainMath(body) });
  }
  return [...explicit, ...plain].sort((left, right) => left.start - right.start);
}
