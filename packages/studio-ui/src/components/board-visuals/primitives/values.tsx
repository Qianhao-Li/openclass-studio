import type { ReactNode } from "react";
import { tone, type Tone, Label, Stack } from "./content";

export function Scale(value: number, min = 0, max = 1) {
  if (![min, max, value].every(Number.isFinite) || max <= min) throw new RangeError("Invalid data domain");
  return (value - min) / (max - min);
}
const clamp = (ratio: number) => Math.min(1, Math.max(0, Scale(ratio)));
const pct = (ratio: number) => clamp(ratio) * 100 + "%";
export function formatValue(value?: number | null, digits = 2, locale = "zh-CN") {
  if (value == null || !Number.isFinite(value)) return "—";
  return (Object.is(value, -0) ? 0 : value).toLocaleString(locale, { maximumFractionDigits: digits });
}
export function Unit({ children }: { children: ReactNode }) {
  return <span className="bp-unit">{children}</span>;
}
type Reading = { value: number | null; unit?: string; digits?: number; locale?: string };
export function Value({ value, unit, digits, locale }: Reading) {
  return (
    <span className="bp-number">
      {formatValue(value, digits, locale)}
      {unit && Number.isFinite(value) && <Unit>{unit}</Unit>}
    </span>
  );
}
export function Metric({ label, ...props }: Reading & { label: string }) {
  return (
    <Stack gap={2}>
      <Label>{label}</Label>
      <span className="bp-metric">
        <Value {...props} />
      </span>
    </Stack>
  );
}
export function Interval({
  low,
  high,
  unit,
  approx = false,
  digits,
}: {
  low: number;
  high: number;
  unit?: string;
  approx?: boolean;
  digits?: number;
}) {
  if (!Number.isFinite(low) || !Number.isFinite(high) || low > high) return <>—</>;
  return (
    <span className="bp-number">
      {approx ? "≈ " : ""}
      {formatValue(low, digits)} – {formatValue(high, digits)}
      {unit && <Unit>{unit}</Unit>}
    </span>
  );
}
export function Delta({
  base,
  value,
  mode = "absolute",
  locale,
  unit,
  digits,
}: Reading & { base: number; mode?: "absolute" | "relative" | "points" }) {
  if (
    value == null ||
    !Number.isFinite(base) ||
    !Number.isFinite(value) ||
    (mode === "relative" && base === 0)
  )
    return <>—</>;
  const n =
    mode === "relative"
      ? ((value - base) / Math.abs(base)) * 100
      : mode === "points"
        ? 100 * (value - base)
        : value - base;
  return (
    <span className="bp-number">
      {n > 0 ? "+" : ""}
      <Value
        value={n}
        locale={locale}
        unit={mode === "relative" ? "%" : mode === "points" ? "pp" : unit}
        digits={digits}
      />
    </span>
  );
}
export function Track({
  children,
  height = 10,
  label,
}: {
  children?: ReactNode;
  height?: number;
  label?: string;
}) {
  return (
    <div className="bp-track" style={{ height }} role={label ? "img" : undefined} aria-label={label}>
      {children}
    </div>
  );
}
export function Fill({
  from = 0,
  to,
  color = "teal",
  hatched = false,
}: {
  from?: number;
  to: number;
  color?: Tone;
  hatched?: boolean;
}) {
  return (
    <span
      className={"bp-fill" + (hatched ? " bp-hatch" : "")}
      style={{
        left: pct(Math.min(from, to)),
        width: pct(Math.abs(clamp(to) - clamp(from))),
        color: tone(color),
      }}
    />
  );
}
export function Slot({ active = false, color = "teal" }: { active?: boolean; color?: Tone }) {
  return <span aria-hidden className="bp-slot" style={{ background: active ? tone(color) : undefined }} />;
}
export function Rating({
  label,
  value,
  count = 5,
  color = "teal",
}: {
  label: string;
  value: number | null;
  count?: number;
  color?: Tone;
}) {
  if (
    !Number.isInteger(count) ||
    count < 1 ||
    count > 100 ||
    value == null ||
    !Number.isInteger(value) ||
    value < 0 ||
    value > count
  )
    return <>—</>;
  return (
    <span
      className="bp-slots"
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={count}
      aria-valuenow={value}
    >
      {Array.from({ length: count }, (_, i) => (
        <Slot key={i} active={i < value} color={color} />
      ))}
    </span>
  );
}
export function Tick({ at, label }: { at: number; label?: string }) {
  return (
    <span className="bp-tick" style={{ left: pct(at) }}>
      <span>{label}</span>
    </span>
  );
}
export function Indicator({ at }: { at: number }) {
  return <span className="bp-indicator" style={{ left: pct(at) }} />;
}
export function ComparisonBar({
  value,
  min = 0,
  max,
  unit,
  digits,
  locale,
  label,
  color = "teal",
}: Reading & { label: string; min?: number; max: number; color?: Tone }) {
  if (value == null || ![value, min, max].every(Number.isFinite) || min > 0 || max < 0 || min >= max)
    return <>—</>;
  const zero = Scale(0, min, max);
  return (
    <div className="bp-series">
      <div className="bp-pair">
        <Label>{label}</Label>
        <Value value={value} unit={unit} digits={digits} locale={locale} />
      </div>
      <Track label={label + " " + value + (unit || "")}>
        <Fill from={zero} to={Scale(value, min, max)} color={color} />
        {zero > 0 && zero < 1 && <Tick at={zero} />}
      </Track>
      {(value < min || value > max) && (
        <span className="bp-error">
          [{min}, {max}] ↗
        </span>
      )}
    </div>
  );
}
export function Progress({
  label,
  value,
  total,
  color = "teal",
}: {
  label: string;
  value: number;
  total: number;
  color?: Tone;
}) {
  if (!Number.isFinite(total) || total <= 0 || !Number.isFinite(value) || value < 0) return <>—</>;
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={total}
      aria-valuenow={Math.min(total, value)}
      aria-valuetext={value + " / " + total}
    >
      <Track>
        <Fill color={color} to={value / total} />
      </Track>
    </div>
  );
}
export function Arc({
  ratio,
  color = "teal",
  size = 100,
  label,
  children,
}: {
  ratio: number;
  color?: Tone;
  size?: number;
  label: string;
  children?: ReactNode;
}) {
  return (
    <span className="bp-arc" style={{ width: size, maxWidth: "100%" }} role="img" aria-label={label}>
      <svg viewBox="0 0 100 100" width="100%" aria-hidden>
        <circle cx={50} cy={50} r={43} stroke="var(--bp-rail)" strokeWidth={9} fill="none" />
        {ratio > 0 && (
          <circle
            transform="rotate(-90 50 50)"
            cx={50}
            cy={50}
            r={43}
            stroke={tone(color)}
            strokeWidth={9}
            fill="none"
            pathLength={1}
            strokeDasharray={clamp(ratio) + " 1"}
            strokeLinecap="round"
          />
        )}
      </svg>
      <span>{children}</span>
    </span>
  );
}
export function Matrix({
  data,
  label,
  min,
  max,
  digits = 2,
}: {
  data: readonly (readonly (number | null)[])[];
  label: string;
  min: number;
  max: number;
  digits?: number;
}) {
  if (
    !Number.isFinite(min) ||
    !Number.isFinite(max) ||
    !data[0]?.length ||
    data.some((r) => r.length !== data[0].length) ||
    !(min < max)
  )
    return <>—</>;
  const render = (n: number | null) => {
    if (n === null || !Number.isFinite(n)) return "var(--bp-rail)";
    const diverges = min < 0 && max > 0;
    const depth = diverges ? Math.abs(n) / Math.max(-min, max) : Scale(n, min, max);
    return `color-mix(in srgb, ${tone(diverges && n < 0 ? "amber" : "teal")} ${pct(0.04 + clamp(depth) * 0.48)},var(--bp-card))`;
  };
  return (
    <div className="bp-matrix">
      <table aria-label={label}>
        <tbody>
          {data.map((r, i) => (
            <tr key={i}>
              {r.map((n, j) => (
                <td key={j} style={{ background: render(n) }}>
                  {formatValue(n, digits)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
export { Arc as Ring };
