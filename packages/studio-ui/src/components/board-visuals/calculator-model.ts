import { z } from "zod/v4";
import { compileCalculation } from "./math-expression";

const label = z.string().trim().min(1).max(180);
const input = z
  .object({
    id: z
      .string()
      .regex(/^[a-zA-Z]+$/)
      .refine(
        (x) =>
          ![
            "pi",
            "e",
            "sin",
            "cos",
            "tan",
            "exp",
            "log",
            "ln",
            "sqrt",
            "abs",
            "asin",
            "acos",
            "atan",
            "min",
            "max",
            "pow",
            "constructor",
            "prototype",
          ].includes(x),
      ),
    label,
    min: z.number().finite(),
    max: z.number().finite(),
    step: z.number().finite().positive(),
    initial: z.number().finite(),
    unit: z.string().max(40).optional(),
  })
  .refine(
    (v) => v.min < v.max && v.initial >= v.min && v.initial <= v.max,
    "Initial input must be within the range",
  );

export const calculatorSchema = z.object({
  kind: z.literal("calculator"),
  inputs: z.array(input).min(1).max(16).refine((items) => new Set(items.map((item) => item.id)).size === items.length),
  outputs: z
    .array(
      z.object({
        label,
        expression: z.string().min(1).max(320),
        digits: z.number().int().min(0).max(8).default(2),
        unit: z.string().max(40).optional(),
      }),
    )
    .min(1)
    .max(24),
});

export type CalculatorData = z.infer<typeof calculatorSchema>;

export function validateCalculation(a: CalculatorData) {
  const names = a.inputs.map((v) => v.id),
    values = Object.fromEntries(a.inputs.map((v) => [v.id, v.initial]));
  for (const out of a.outputs) {
    if (!Number.isFinite(compileCalculation(out.expression, names)(values)))
      throw new Error("Calculation must be finite at the default inputs");
  }
}
