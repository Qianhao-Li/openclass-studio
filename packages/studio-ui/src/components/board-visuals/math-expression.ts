/** Parse a bounded mathematical expression into arithmetic functions. No script evaluation. */
export function compileExpression(input: string): (x: number) => number {
  return parseMath(input, { x: (x: number) => x });
}

/** The same grammar drives saved expressions and edits in the plot's equation list. */
export function compilePlotEquation(source: string) {
  const equation = source.trim().replace(/＝/g, "=");
  if (/^x\s*=/.test(equation)) {
    const x = compileCalculation(equation.replace(/^x\s*=/, ""), [])({});
    if (!Number.isFinite(x)) throw new Error("Expected a finite vertical-line coordinate");
    return { kind: "vertical" as const, x };
  }
  return { kind: "function" as const, evaluate: compileExpression(equation.replace(/^y\s*=/, "")) };
}

/** Bind named numeric inputs once; a slider movement only evaluates the resulting function. */
export function compileCalculation(
  input: string,
  names: string[],
): (values: Record<string, number>) => number {
  return parseMath(
    input,
    Object.fromEntries(
      names.map((name) => [name, (values: Record<string, number>) => values[name]]),
    ),
  );
}

function parseMath<T>(
  input: string,
  variables: Record<string, (values: T) => number>,
): (values: T) => number {
  const functions: Record<string, (x: number) => number> = {
    sin: Math.sin,
    cos: Math.cos,
    tan: Math.tan,
    exp: Math.exp,
    log: Math.log,
    ln: Math.log,
    sqrt: Math.sqrt,
    abs: Math.abs,
    asin: Math.asin,
    acos: Math.acos,
    atan: Math.atan,
  };
  const binary: Record<string, (a: number, b: number) => number> = {
    min: Math.min,
    max: Math.max,
    pow: Math.pow,
  };
  const compact = input
    .replace(/\s+/g, "")
    .replace(/[−–]/g, "-")
    .replace(/[×·]/g, "*")
    .replace(/π/g, "pi")
    .replace(
      /[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+/gu,
      (power) =>
        "^(" + Array.from(power, (c) => "0123456789+-"["⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻".indexOf(c)]).join("") + ")",
    );
  const tokens =
    compact.match(
      /(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?|[a-zA-Z]+|<=|>=|==|!=|[<>()?:,+*/^-]/g,
    ) ?? [];
  if (!tokens.length || tokens.length > 160 || tokens.join("") !== compact)
    throw new Error("Invalid mathematical expression");
  let pos = 0;
  type Fn = (values: T) => number;
  const comparisons: Record<string, (a: number, b: number) => boolean> = {
    "<": (a, b) => a < b,
    ">": (a, b) => a > b,
    "<=": (a, b) => a <= b,
    ">=": (a, b) => a >= b,
    "==": (a, b) => a === b,
    "!=": (a, b) => a !== b,
  };
  function expression(): Fn {
    let value = term(0);
    const operator = tokens[pos];
    if (Object.hasOwn(comparisons, operator)) {
      pos++;
      const left = value,
        right = term(0);
      value = (x) => Number(comparisons[operator](left(x), right(x)));
    }
    if (tokens[pos] !== "?") return value;
    pos++;
    const yes = expression();
    if (tokens[pos++] !== ":") throw new Error("Missing alternative in conditional expression");
    const no = expression();
    return (x) => (value(x) ? yes(x) : no(x));
  }
  function term(precedence: number): Fn {
    const token = tokens[pos++];
    let left: Fn;
    if (token === "-" || token === "+") {
      const child = term(3);
      left = (x) => (token === "-" ? -1 : 1) * child(x);
    } else if (token === "(") {
      left = expression();
      if (tokens[pos++] !== ")") throw new Error("Missing closing parenthesis");
    } else if (Object.hasOwn(functions, token) || Object.hasOwn(binary, token)) {
      if (tokens[pos++] !== "(") throw new Error("Use parentheses after the function name");
      const arg = expression();
      if (Object.hasOwn(binary, token)) {
        if (tokens[pos++] !== ",") throw new Error("Expected two function arguments");
        const other = expression();
        left = (x) => binary[token](arg(x), other(x));
      } else left = (x) => functions[token](arg(x));
      if (tokens[pos++] !== ")") throw new Error("Missing closing parenthesis");
    } else if (Object.hasOwn(variables, token)) left = variables[token];
    else {
      const value = token === "pi" ? Math.PI : token === "e" ? Math.E : Number(token);
      if (!Number.isFinite(value)) throw new Error("Unsupported mathematical term");
      left = () => value;
    }
    while (pos < tokens.length) {
      const next = tokens[pos];
      if ([")", ",", "?", ":"].includes(next) || Object.hasOwn(comparisons, next)) break;
      const explicit = "+-*/^".includes(next);
      const op = explicit ? next : "*";
      const level = op === "+" || op === "-" ? 1 : op === "^" ? 4 : 2;
      if (level < precedence) break;
      if (explicit) pos++;
      const a = left,
        b = term(op === "^" ? level : level + 1);
      left = (x) =>
        op === "+"
          ? a(x) + b(x)
          : op === "-"
            ? a(x) - b(x)
            : op === "*"
              ? a(x) * b(x)
              : op === "/"
                ? a(x) / b(x)
                : a(x) ** b(x);
    }
    return left;
  }
  const result = expression();
  if (pos !== tokens.length) throw new Error("Unexpected closing parenthesis");
  return result;
}
