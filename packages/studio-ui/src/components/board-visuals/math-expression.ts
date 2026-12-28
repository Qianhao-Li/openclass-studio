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
const comparisons: Record<string, (a: number, b: number) => boolean> = {
  "<": (a, b) => a < b,
  ">": (a, b) => a > b,
  "<=": (a, b) => a <= b,
  ">=": (a, b) => a >= b,
  "==": (a, b) => a === b,
  "!=": (a, b) => a !== b,
};

// The numeric evaluator and equation captions must agree on precedence, implicit
// multiplication, function arguments and the scope of a leading sign.
export interface MathSyntax<T> {
  atom: (token: string) => T;
  group: (value: T) => T;
  sign: (op: string, value: T) => T;
  call: (name: string, a: T, b?: T) => T;
  operation: (op: string, a: T, b: T) => T;
  condition: (test: T, yes: T, no: T) => T;
}

function parseMath<T>(input: string, variables: Record<string, (values: T) => number>) {
  type Fn = (values: T) => number;
  return readMath<Fn>(input, variables, {
    atom(token) {
      if (Object.hasOwn(variables, token)) return variables[token];
      const value = token === "pi" ? Math.PI : token === "e" ? Math.E : Number(token);
      return () => value;
    },
    group: (value) => value,
    sign: (op, value) => (x) => (op === "-" ? -1 : 1) * value(x),
    call: (name, a, b) => b ? (x) => binary[name](a(x), b(x)) : (x) => functions[name](a(x)),
    condition: (test, yes, no) => (x) => test(x) ? yes(x) : no(x),
    operation(op, a, b) {
      if (Object.hasOwn(comparisons, op)) return (x) => Number(comparisons[op](a(x), b(x)));
      switch (op) {
        case "+": return (x) => a(x) + b(x);
        case "-": return (x) => a(x) - b(x);
        case "*": return (x) => a(x) * b(x);
        case "/": return (x) => a(x) / b(x);
        default: return (x) => a(x) ** b(x);
      }
    },
  });
}

export function readMath<T>(input: string, variables: Record<string, unknown>, syntax: MathSyntax<T>): T {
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
  function expression(): T {
    let value = term(0);
    const operator = tokens[pos];
    if (Object.hasOwn(comparisons, operator)) {
      pos++;
      value = syntax.operation(operator, value, term(0));
    }
    if (tokens[pos] !== "?") return value;
    pos++;
    const yes = expression();
    if (tokens[pos++] !== ":") throw new Error("Missing alternative in conditional expression");
    return syntax.condition(value, yes, expression());
  }
  function term(precedence: number): T {
    const token = tokens[pos++];
    let left: T;
    if (token === "-" || token === "+") {
      left = syntax.sign(token, term(3));
    } else if (token === "(") {
      left = syntax.group(expression());
      if (tokens[pos++] !== ")") throw new Error("Missing closing parenthesis");
    } else if (Object.hasOwn(functions, token) || Object.hasOwn(binary, token)) {
      if (tokens[pos++] !== "(") throw new Error("Use parentheses after the function name");
      const arg = expression();
      if (Object.hasOwn(binary, token)) {
        if (tokens[pos++] !== ",") throw new Error("Expected two function arguments");
        left = syntax.call(token, arg, expression());
      } else left = syntax.call(token, arg);
      if (tokens[pos++] !== ")") throw new Error("Missing closing parenthesis");
    } else {
      if (!Object.hasOwn(variables, token) && token !== "pi" && token !== "e" && !Number.isFinite(Number(token)))
        throw new Error("Unsupported mathematical term");
      left = syntax.atom(token);
    }
    while (pos < tokens.length) {
      const next = tokens[pos];
      if ([")", ",", "?", ":"].includes(next) || Object.hasOwn(comparisons, next)) break;
      const explicit = "+-*/^".includes(next);
      const op = explicit ? next : "*";
      const level = op === "+" || op === "-" ? 1 : op === "^" ? 4 : 2;
      if (level < precedence) break;
      if (explicit) pos++;
      left = syntax.operation(op, left, term(op === "^" ? level : level + 1));
    }
    return left;
  }
  const result = expression();
  if (pos !== tokens.length) throw new Error("Unexpected closing parenthesis");
  return result;
}
