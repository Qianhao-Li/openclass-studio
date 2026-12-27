import { useMemo, useState } from "react";
import { compileCalculation } from "./math-expression";
import type { CalculatorData } from "./calculator-model";

export function Calculator({ data, labels }: { data: CalculatorData; labels: { reset: string } }) {
  const initial = useMemo(
    () => Object.fromEntries(data.inputs.map((i) => [i.id, i.initial])),
    [data],
  );
  const formulas = useMemo(
    () =>
      data.outputs.map((o) =>
        compileCalculation(
          o.expression,
          data.inputs.map((i) => i.id),
        ),
      ),
    [data],
  );
  const [values, setValues] = useState(initial);
  return (
    <div className="oc-calculator">
      {data.inputs.map((i) => (
        <label key={i.id} className="oc-field">
          <span>
            {i.label}{" "}
            <output>
              {values[i.id]} {i.unit}
            </output>
          </span>
          <input
            type="range"
            aria-label={i.label}
            min={i.min}
            max={i.max}
            step={i.step}
            value={values[i.id]}
            onChange={(e) => setValues((old) => ({ ...old, [i.id]: e.target.valueAsNumber }))}
          />
        </label>
      ))}
      <dl>
        {data.outputs.map((o, index) => {
          const value = formulas[index](values);
          return (
            <div key={index}>
              <dt>{o.label}</dt>
              <dd>
                <output aria-label={o.label}>
                  {Number.isFinite(value) ? Number(value.toFixed(o.digits)) : "—"} {o.unit}
                </output>
              </dd>
            </div>
          );
        })}
      </dl>
      <button type="button" onClick={() => setValues(initial)}>
        {labels.reset}
      </button>
    </div>
  );
}
