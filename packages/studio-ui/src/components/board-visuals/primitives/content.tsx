import { useId, type ReactNode } from "react";
import katex from "katex";
import {
  Check as CheckMark,
  X,
  Plus,
  Minus,
  Info,
  ArrowRight,
  Play,
  Pause,
  RotateCcw,
  BookOpen,
  TriangleAlert,
} from "lucide-react";

export type Tone = "ink" | "muted" | "teal" | "blue" | "amber" | "red" | "violet";
export function tone(c: Tone = "ink") {
  return "var(--bp-" + c + ")";
}
export type Content = { children: ReactNode };
type Flow = Content & {
  gap?: number;
  align?: "start" | "center" | "end" | "stretch" | "baseline";
  spread?: boolean;
  wrap?: boolean;
};
function Flex({ children, gap = 10, align, spread, wrap, vertical }: Flow & { vertical?: boolean }) {
  return (
    <div
      className="bp-flex"
      style={{
        gap,
        flexDirection: vertical ? "column" : "row",
        alignItems: align ?? (vertical ? "stretch" : "center"),
        justifyContent: spread ? "space-between" : undefined,
        flexWrap: wrap ? "wrap" : undefined,
      }}
    >
      {children}
    </div>
  );
}
export function Stack(props: Flow) {
  return <Flex {...props} vertical />;
}
export function Row(props: Flow) {
  return <Flex {...props} />;
}
export function Grid({
  columns = 2,
  min,
  gap = 10,
  children,
}: Content & { columns?: number; min?: number; gap?: number }) {
  const size = min ? `repeat(auto-fit,minmax(min(100%,${min}px),1fr))` : `repeat(${columns},minmax(0,1fr))`;
  return (
    <div className="bp-grid" style={{ gridTemplateColumns: size, gap }}>
      {children}
    </div>
  );
}
export function Box({
  children,
  color,
  outline = false,
  pad = 14,
}: Content & { color?: Tone; outline?: boolean; pad?: number }) {
  return (
    <div
      className="bp-box"
      style={{
        padding: pad,
        border: outline ? "1px solid var(--bp-border)" : undefined,
        background: color ? "color-mix(in srgb," + tone(color) + " 9%,transparent)" : "var(--bp-card)",
      }}
    >
      {children}
    </div>
  );
}
export const Card = (props: Content & { color?: Tone }) => <Box outline {...props} />;
export function Spacer({ size = 12 }: { size?: number }) {
  return <span aria-hidden className="bp-spacer" style={{ width: size, height: size }} />;
}
export function Overlay({ children }: Content) {
  return <div className="bp-overlay">{children}</div>;
}
export function Rail({ children, label }: Content & { label: string }) {
  return (
    <div role="region" aria-label={label} className="bp-rail" tabIndex={0}>
      {children}
    </div>
  );
}
export function Divider() {
  return <hr className="bp-divider" />;
}
export function Stripe({ color = "teal", children }: Content & { color?: Tone }) {
  return (
    <div className="bp-stripe" style={{ borderInlineStartColor: tone(color) }}>
      {children}
    </div>
  );
}
export function Heading({ children, level = 3 }: Content & { level?: 1 | 2 | 3 | 4 | 5 | 6 }) {
  const H = `h${level}` as "h3";
  return <H className="bp-heading">{children}</H>;
}
export function Text({ children, color = "ink" }: Content & { color?: Tone }) {
  return (
    <span className="bp-text" style={{ color: tone(color) }}>
      {children}
    </span>
  );
}
export function Strong({ children }: Content) {
  return <strong className="bp-strong">{children}</strong>;
}
export function Note({ children }: Content) {
  return <small className="bp-note">{children}</small>;
}
export function Label({ children, htmlFor }: Content & { htmlFor?: string }) {
  return htmlFor ? (
    <label className="bp-label" htmlFor={htmlFor}>
      {children}
    </label>
  ) : (
    <span className="bp-label">{children}</span>
  );
}
export function Quote({ children, source }: Content & { source?: string }) {
  return (
    <blockquote className="bp-quote">
      {children}
      {source && <cite>{source}</cite>}
    </blockquote>
  );
}
export function List({
  items,
  ordered = false,
  start = 1,
}: {
  items: readonly ReactNode[];
  ordered?: boolean;
  start?: number;
}) {
  const L = ordered ? "ol" : "ul";
  return (
    <L className="bp-list" start={ordered ? start : undefined}>
      {items.map((item, i) => (
        <li key={i}>{item}</li>
      ))}
    </L>
  );
}
export function Code({ text, inline = false }: { text: string; inline?: boolean }) {
  const c = <code className="bp-code">{text}</code>;
  return inline ? c : <pre className="bp-pre">{c}</pre>;
}
export function Ref({
  children,
  onOpen,
  target,
}: Content & { target: string; onOpen?: (key: string) => void }) {
  return onOpen ? (
    <button type="button" className="bp-ref" onClick={() => onOpen(target)}>
      {children}
    </button>
  ) : (
    <span className="bp-source">{children}</span>
  );
}
export const Citation = Ref;
const icons = {
  check: CheckMark,
  minus: Minus,
  plus: Plus,
  close: X,
  info: Info,
  arrow: ArrowRight,
  play: Play,
  pause: Pause,
  reset: RotateCcw,
  book: BookOpen,
  alert: TriangleAlert,
};
export function Icon({
  name,
  label,
  color,
  size = 16,
}: {
  name: keyof typeof icons;
  label?: string;
  color?: Tone;
  size?: number;
}) {
  const Shape = icons[name];
  return (
    <Shape
      size={size}
      aria-label={label}
      aria-hidden={!label}
      role={label ? "img" : undefined}
      color={color ? tone(color) : "currentColor"}
    />
  );
}
export function Dot({
  color = "teal",
  square = false,
  size = 9,
}: {
  color?: Tone;
  square?: boolean;
  size?: number;
}) {
  return (
    <span
      aria-hidden
      className="bp-dot"
      style={{ width: size, height: size, background: tone(color), borderRadius: square ? 2 : "50%" }}
    />
  );
}
export function Badge({ children, color = "teal" }: Content & { color?: Tone }) {
  return (
    <span className="bp-badge" style={{ color: tone(color) }}>
      {children}
    </span>
  );
}
export function HeadCell({ scope = "col", children }: Content & { scope?: "row" | "col" }) {
  return <th scope={scope}>{children}</th>;
}
export function Cell({ children, numeric }: Content & { numeric?: boolean }) {
  return <td className={numeric ? "bp-num" : undefined}>{children}</td>;
}
export function Table({
  caption,
  columns,
  children,
}: Content & { caption: string; columns: readonly ReactNode[] }) {
  const id = useId();
  return (
    <div className="bp-table" role="region" tabIndex={0} aria-labelledby={id}>
      <table>
        <caption id={id}>{caption}</caption>
        <thead>
          <tr>
            {columns.map((c, i) => (
              <HeadCell key={i}>{c}</HeadCell>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}
export function Formula({ tex, display = false }: { tex: string; display?: boolean }) {
  let html: string;
  try {
    html = katex.renderToString(tex, {
      displayMode: display,
      throwOnError: true,
      trust: false,
      maxSize: 8,
      maxExpand: 200,
      strict: "ignore",
      output: "htmlAndMathml",
    });
  } catch {
    return <code className="bp-error">{tex}</code>;
  }
  return (
    <span
      className={display ? "bp-formula bp-display" : "bp-formula"}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
export function Op({
  name,
  lower,
  upper,
}: {
  name: "max" | "min" | "lim" | "sum" | "prod" | "int" | "sup" | "inf";
  lower?: string;
  upper?: string;
}) {
  return (
    <Formula
      tex={
        "\\displaystyle\\" +
        name +
        "\\limits" +
        (lower ? "_{" + lower + "}" : "") +
        (upper ? "^{" + upper + "}" : "")
      }
    />
  );
}
export function Limit({
  operator,
  variable,
  to,
}: {
  operator: "lim" | "min" | "max" | "sup" | "inf";
  variable: string;
  to?: string;
}) {
  return <Op name={operator} lower={variable + (to ? "\\to " + to : "")} />;
}
export { Formula as Math, Note as Caption };
