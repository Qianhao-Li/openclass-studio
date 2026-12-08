import "./calculator.css";
import { Calculator } from "./calculator";
import { calculatorSchema, validateCalculation } from "./calculator-model";
import type { VisualProps } from "./types";

export default function Activity({ spec }: VisualProps) {
  const result = calculatorSchema.safeParse(spec.payload);
  if (!result.success) return <p role="alert">{spec.title}</p>;
  validateCalculation(result.data);
  const locale = (spec.payload as { locale?: string }).locale || navigator.language;
  const reset = locale.startsWith("zh") ? "复位" : locale.startsWith("fr") ? "Réinitialiser" : "Reset";
  return <Calculator data={result.data} labels={{ reset }} />;
}
