import "./calculator.css";
import { Quiz, quizSchema, translations } from "./prediction";
import { Calculator } from "./calculator";
import { calculatorSchema, validateCalculation } from "./calculator-model";
import type { VisualProps } from "./types";

export default function Activity({ spec }: VisualProps) {
  const prediction = quizSchema.safeParse(spec.payload);
  if (prediction.success) {
    const lang = prediction.data.locale || navigator.language;
    const labels = lang.startsWith("zh") ? translations.zh : lang.startsWith("fr") ? translations.fr : translations.en;
    return <Quiz data={prediction.data} labels={labels} />;
  }
  const result = calculatorSchema.safeParse(spec.payload);
  if (!result.success) return <p role="alert">{spec.title}</p>;
  validateCalculation(result.data);
  const locale = (spec.payload as { locale?: string }).locale || navigator.language;
  const reset = locale.startsWith("zh") ? "复位" : locale.startsWith("fr") ? "Réinitialiser" : "Reset";
  return <Calculator data={result.data} labels={{ reset }} />;
}
