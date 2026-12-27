import { useId, useState, type ReactNode, type KeyboardEvent, type PointerEvent } from "react";

type Field<T> = { label: string; value: T; onChange: (next: T) => void; disabled?: boolean };
type Numeric = Field<number> & { min: number; max: number; step?: number; valueText?: string };
type Options = Field<string> & { options: readonly { id: string; label: string; disabled?: boolean }[] };
const bound = (v: number, min: number, max: number) => Math.max(min, Math.min(max, v));
export function Button({
  label,
  children,
  onClick,
  disabled,
  pressed,
  primary,
}: {
  label?: string;
  children: ReactNode;
  onClick: () => void;
  disabled?: boolean;
  pressed?: boolean;
  primary?: boolean;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={pressed}
      className={primary ? "bp-btn bp-primary" : "bp-btn"}
      disabled={disabled}
      onClick={onClick}
    >
      {children}
    </button>
  );
}
export function Slider({ label, value, onChange, min, max, step = 1, disabled, valueText }: Numeric) {
  const invalid = ![min, max, value, step].every(Number.isFinite) || step <= 0 || min >= max;
  const pc = invalid ? 0 : 100 * bound((value - min) / (max - min), 0, 1);
  return (
    <input
      className="bp-slider"
      aria-label={label}
      aria-valuetext={valueText}
      type="range"
      min={min}
      max={max}
      step={step}
      style={{ backgroundSize: pc + "% 5px, 100% 5px" }}
      disabled={disabled || invalid}
      value={invalid ? 0 : bound(value, min, max)}
      onChange={(e) => onChange(e.currentTarget.valueAsNumber)}
    />
  );
}
export function Entry({ label, value, onChange, min, max, step = 1, disabled }: Numeric) {
  // Preserve intermediate strings such as "-" while keeping the committed number valid.
  const [draft, setDraft] = useState<string | null>(null);
  const parse = (s: string) =>
    s.trim() !== "" && /^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(s.trim()) ? Number(s) : NaN;
  const valid = (n: number) =>
    Number.isFinite(n) &&
    n >= min &&
    n <= max &&
    step > 0 &&
    Math.abs((n - min) / step - Math.round((n - min) / step)) < 1e-7;
  const change = (s: string) => {
    setDraft(s);
    const n = parse(s);
    if (valid(n)) onChange(n);
  };
  return (
    <input
      className="bp-input"
      role="spinbutton"
      inputMode="decimal"
      type="text"
      aria-label={label}
      value={draft ?? String(value)}
      disabled={disabled}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={value}
      aria-invalid={draft !== null && !valid(parse(draft))}
      onChange={(e) => change(e.target.value)}
      onBlur={() => setDraft(null)}
      onKeyDown={(e) => {
        if (e.key === "Escape" || e.key === "Enter") {
          e.preventDefault();
          setDraft(null);
        }
        if (e.key === "ArrowUp" || e.key === "ArrowDown") {
          e.preventDefault();
          const i = Math.round((value - min) / step) + (e.key === "ArrowUp" ? 1 : -1);
          const next = Number(
            (min + bound(i, 0, Math.floor((max - min) / step + 1e-8)) * step).toPrecision(14),
          );
          if (valid(next)) {
            onChange(next);
            setDraft(null);
          }
        }
      }}
    />
  );
}
export function Input({
  label,
  value,
  onChange,
  disabled,
  placeholder,
  maxLength,
}: Field<string> & { placeholder?: string; maxLength?: number }) {
  return (
    <input
      type="text"
      className="bp-input"
      aria-label={label}
      value={value}
      maxLength={maxLength}
      onChange={(e) => onChange(e.target.value)}
      placeholder={placeholder}
      disabled={disabled}
    />
  );
}
export function Select({ label, value, onChange, disabled, options }: Options) {
  return (
    <select
      aria-label={label}
      className="bp-input bp-select"
      value={value}
      onChange={(e) => onChange(e.target.value)}
      disabled={disabled}
    >
      {options.map((o) => (
        <option key={o.id} value={o.id} disabled={o.disabled}>
          {o.label}
        </option>
      ))}
    </select>
  );
}
export function Choice({ label, value, onChange, options, disabled }: Options) {
  const group = useId();
  return (
    <div className="bp-choice" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <label key={o.id}>
          <input
            type="radio"
            name={group}
            value={o.id}
            checked={value === o.id}
            disabled={disabled || o.disabled}
            onChange={() => onChange(o.id)}
          />
          <span>{o.label}</span>
        </label>
      ))}
    </div>
  );
}
export function Tabs({
  label,
  value,
  onChange,
  options,
  disabled,
  children,
}: Options & { children: (id: string) => ReactNode }) {
  const group = useId();
  const selectable = options.filter((o) => !o.disabled);
  function navigate(e: KeyboardEvent<HTMLButtonElement>, id: string) {
    if (!selectable.length) return;
    const i = selectable.findIndex((o) => o.id === id);
    const keys: Record<string, number> = {
      Home: 0,
      End: selectable.length - 1,
      ArrowLeft: i - 1,
      ArrowRight: i + 1,
    };
    if (!Object.hasOwn(keys, e.key)) return;
    e.preventDefault();
    const next = selectable[(keys[e.key] + selectable.length) % selectable.length].id;
    onChange(next);
    document.getElementById(group + "-" + options.findIndex((o) => o.id === next))?.focus();
  }
  return (
    <div>
      <div className="bp-tabs" role="tablist" aria-label={label}>
        {options.map((o, i) => (
          <button
            key={o.id}
            id={group + "-" + i}
            type="button"
            role="tab"
            disabled={disabled || o.disabled}
            aria-selected={value === o.id}
            tabIndex={value === o.id ? 0 : -1}
            aria-controls={group}
            onKeyDown={(e) => navigate(e, o.id)}
            onClick={() => onChange(o.id)}
          >
            {o.label}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        tabIndex={0}
        id={group}
        aria-labelledby={group + "-" + options.findIndex((o) => o.id === value)}
      >
        {children(value)}
      </div>
    </div>
  );
}
export function Toggle({ label, value, onChange, disabled }: Field<boolean>) {
  return (
    <button
      type="button"
      role="switch"
      className="bp-toggle"
      disabled={disabled}
      aria-checked={value}
      onClick={() => onChange(!value)}
    >
      <span aria-hidden />
      {label}
    </button>
  );
}
export function Check({ label, value, onChange, disabled }: Field<boolean>) {
  return (
    <label className="bp-check">
      <input
        type="checkbox"
        checked={value}
        onChange={(e) => onChange(e.target.checked)}
        disabled={disabled}
      />
      {label}
    </label>
  );
}
export function Fold({
  label,
  value,
  onChange,
  children,
  disabled,
}: Field<boolean> & { children: ReactNode }) {
  const panel = useId();
  return (
    <div className="bp-fold">
      <button
        type="button"
        disabled={disabled}
        aria-expanded={value}
        aria-controls={panel}
        onClick={() => onChange(!value)}
      >
        {label}
        <span aria-hidden>{value ? "−" : "+"}</span>
      </button>
      <div id={panel} hidden={!value}>
        {children}
      </div>
    </div>
  );
}
export type Position = { x: number; y: number };
type Spot = {
  position: Position;
  label: string;
  children?: ReactNode;
  onClick?: () => void;
  selected?: boolean;
};
export function Hotspot({ position, label, children, onClick, selected }: Spot) {
  return (
    <button
      type="button"
      className="bp-spot"
      aria-label={label}
      aria-pressed={selected}
      onClick={onClick}
      style={{ left: position.x + "%", top: position.y + "%" }}
    >
      {children}
    </button>
  );
}
/** Percent coordinates relative to the closest positioned parent. */
export function Draggable({
  position,
  label,
  children,
  onMove,
  step = 1,
}: Spot & { onMove: (next: Position) => void; step?: number }) {
  function move(e: PointerEvent<HTMLButtonElement>) {
    const el = e.currentTarget;
    const rect = el.offsetParent?.getBoundingClientRect();
    if (!el.hasPointerCapture(e.pointerId) || !rect?.width || !rect.height) return;
    onMove({
      x: bound((100 * (e.clientX - rect.left)) / rect.width, 0, 100),
      y: bound((100 * (e.clientY - rect.top)) / rect.height, 0, 100),
    });
  }
  return (
    <button
      className="bp-spot bp-drag"
      type="button"
      aria-label={label + " (" + Math.round(position.x) + ", " + Math.round(position.y) + ")"}
      style={{ left: position.x + "%", top: position.y + "%" }}
      onPointerMove={move}
      onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
      onKeyDown={(e) => {
        const d = e.shiftKey ? step * 5 : step;
        const dirs: Record<string, number[]> = {
          ArrowLeft: [-d, 0],
          ArrowRight: [d, 0],
          ArrowUp: [0, -d],
          ArrowDown: [0, d],
        };
        if (!Object.hasOwn(dirs, e.key)) return;
        e.preventDefault();
        const [dx, dy] = dirs[e.key];
        onMove({ x: bound(position.x + dx, 0, 100), y: bound(position.y + dy, 0, 100) });
      }}
    >
      {children}
    </button>
  );
}
export {
  Entry as NumberInput,
  Choice as SegmentedControl,
  Fold as Accordion,
  Check as Checkbox,
  Toggle as Switch,
};
