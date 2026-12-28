import { useId } from "react";
import { tone, type Tone, type Content } from "./content";
export type XY = readonly [number, number];
export type Ink = { color?: Tone; fill?: Tone; weight?: number; dashed?: boolean; alpha?: number };
function paint({ color = "teal", fill, weight = 2, dashed, alpha = 1 }: Ink) {
  return {
    stroke: tone(color),
    fill: fill ? tone(fill) : "none",
    strokeWidth: weight,
    strokeDasharray: dashed ? "5 5" : undefined,
    opacity: alpha,
  };
}
export function Plane({
  label,
  children,
  width = 280,
  height = 144,
  description,
}: Content & { label: string; width?: number; height?: number; description?: string }) {
  const id = useId();
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0)
    throw new RangeError("Invalid plane size");
  return (
    <svg
      className="bp-plane"
      strokeLinecap="round"
      strokeLinejoin="round"
      width="100%"
      viewBox={"0 0 " + width + " " + height}
      role="img"
      aria-label={label}
      aria-describedby={description ? id : undefined}
    >
      {description && <desc id={id}>{description}</desc>}
      {children}
    </svg>
  );
}
export function Layer({
  children,
  visible = true,
  alpha = 1,
  name,
}: Content & { name?: string; visible?: boolean; alpha?: number }) {
  return (
    <g data-layer={name} opacity={alpha} display={visible ? "inline" : "none"}>
      {children}
    </g>
  );
}
type TransformProps = { at?: XY; scale?: number; turn?: number; center?: XY };
export function Transform({ at = [0, 0], scale = 1, turn = 0, center = [0, 0] }: TransformProps) {
  return `translate(${at.join(" ")}) rotate(${turn} ${center.join(" ")}) scale(${scale})`;
}
export function Group({ children, ...attributes }: Content & TransformProps) {
  return <g transform={Transform(attributes)}>{children}</g>;
}
export function Path({ d, ...props }: Ink & { d: string }) {
  return <path d={d} {...paint(props)} />;
}
export function Line({ from, to, ...props }: Ink & { from: XY; to: XY }) {
  return <line x1={from[0]} y1={from[1]} x2={to[0]} y2={to[1]} {...paint(props)} />;
}
export function Rect({ at, w, h, r = 0, ...props }: Ink & { at: XY; w: number; h: number; r?: number }) {
  return <rect x={at[0]} y={at[1]} width={w} height={h} rx={r} {...paint(props)} />;
}
export function Circle({ at, r, ...props }: Ink & { at: XY; r: number }) {
  return <circle cx={at[0]} cy={at[1]} r={r} {...paint(props)} />;
}
export function Ellipse({ at, rx, ry, ...props }: Ink & { at: XY; rx: number; ry: number }) {
  return <ellipse cx={at[0]} cy={at[1]} rx={rx} ry={ry} {...paint(props)} />;
}
export function Polyline({
  points,
  closed = false,
  ...props
}: Ink & { points: readonly XY[]; closed?: boolean }) {
  if (!points.length) return null;
  return <Path d={"M" + points.map((p) => p.join(" ")).join(" L") + (closed ? " Z" : "")} {...props} />;
}
export function Region({ points, color = "teal", alpha = 0.18, ...props }: Ink & { points: readonly XY[] }) {
  return <Polyline closed points={points} color={color} alpha={alpha} fill={color} {...props} />;
}
export function Polygon({ points, ...props }: Ink & { points: readonly XY[] }) {
  return <Polyline closed points={points} {...props} />;
}
export function CircularArc({
  center,
  r,
  start,
  end,
  ...props
}: Ink & { center: XY; r: number; start: number; end: number }) {
  if (Math.abs(end - start) >= 360) return <Circle at={center} r={r} {...props} />;
  const point = (a: number) =>
    [center[0] + r * Math.cos((a * Math.PI) / 180), center[1] + r * Math.sin((a * Math.PI) / 180)].join(" ");
  return (
    <Path
      d={`M${point(start)} A${r} ${r} 0 ${Math.abs(end - start) > 180 ? 1 : 0} ${end > start ? 1 : 0} ${point(end)}`}
      {...props}
    />
  );
}
export function Arrow({ from, to, head = 7, ...props }: Ink & { from: XY; to: XY; head?: number }) {
  const angle = Math.atan2(to[1] - from[1], to[0] - from[0]);
  const length = Math.hypot(to[0] - from[0], to[1] - from[1]);
  if (!length) return null;
  const size = Math.min(length * 0.5, head);
  return (
    <Group at={from} turn={(angle * 180) / Math.PI}>
      <Line from={[0, 0]} to={[length, 0]} {...props} />
      <Polyline
        points={[
          [length - size, -size * 0.62],
          [length, 0],
          [length - size, size * 0.62],
        ]}
        {...props}
        dashed={false}
      />
    </Group>
  );
}
export function Point({ at, r = 4, color = "teal" }: { at: XY; r?: number; color?: Tone }) {
  return <Circle at={at} r={r} fill={color} color={color} weight={0} />;
}
export function Vector({ at, delta, factor = 1, ...ink }: Ink & { at: XY; delta: XY; factor?: number }) {
  return <Arrow from={at} to={[at[0] + delta[0] * factor, at[1] + delta[1] * factor]} {...ink} />;
}
export function Annotation({
  at,
  children,
  size = 12,
  color = "ink",
  align = "middle",
}: Content & { at: XY; size?: number; color?: Tone; align?: "start" | "middle" | "end" }) {
  return (
    <text
      x={at[0]}
      y={at[1]}
      fill={tone(color)}
      fontSize={size}
      textAnchor={align}
      dominantBaseline="central"
    >
      {children}
    </text>
  );
}
export function Callout({
  at,
  offset,
  children,
  color = "ink",
}: Content & { at: XY; offset: XY; color?: Tone }) {
  const [x, y] = offset;
  return (
    <Group at={at}>
      <Polyline
        points={[
          [0, 0],
          [x * 0.7, y],
          [x, y],
        ]}
        weight={1.2}
        color={color}
      />
      <Point at={[0, 0]} r={3} color={color} />
      <Annotation
        at={[x + Math.sign(x) * 5, y]}
        align={x > 0 ? "start" : x < 0 ? "end" : "middle"}
        color={color}
      >
        {children}
      </Annotation>
    </Group>
  );
}
export function Pin({ at, color = "red", symbol = "×" }: { at: XY; color?: Tone; symbol?: string }) {
  return (
    <Group at={at}>
      <Point at={[0, 0]} r={10} color={color} />
      <text x={0} y={0} dominantBaseline="central" textAnchor="middle" fontSize={15} fill="white">
        {symbol}
      </text>
    </Group>
  );
}
export function Node({
  at,
  color = "blue",
  radius = 15,
  label,
}: {
  at: XY;
  color?: Tone;
  radius?: number;
  label: string;
}) {
  const lines = label.split("\n");
  return (
    <Group at={at}>
      <Circle at={[0, 0]} r={radius} color={color} fill={color} alpha={0.14} />
      <Circle at={[0, 0]} r={radius} color={color} weight={1.5} />
      {lines.map((line, i) => (
        <Annotation key={i} at={[0, (i - (lines.length - 1) / 2) * 15]} color={color}>
          {line}
        </Annotation>
      ))}
    </Group>
  );
}
export function Edge({
  from,
  to,
  trim = 0,
  directed = false,
  label,
  ...ink
}: Ink & { from: XY; to: XY; trim?: number; directed?: boolean; label?: string }) {
  const length = Math.hypot(from[0] - to[0], from[1] - to[1]);
  if (length <= 2 * trim) return null;
  const pos = (t: number): XY => [from[0] + (to[0] - from[0]) * t, from[1] + (to[1] - from[1]) * t];
  const Segment = directed ? Arrow : Line;
  return (
    <>
      <Segment from={pos(trim / length)} to={pos(1 - trim / length)} {...ink} />
      {label && <Annotation at={[pos(0.5)[0], pos(0.5)[1] - 10]}>{label}</Annotation>}
    </>
  );
}
export function Mesh({
  w = 280,
  h = 144,
  columns = 14,
  rows = 8,
  color = "muted",
}: {
  w?: number;
  h?: number;
  columns?: number;
  rows?: number;
  color?: Tone;
}) {
  for (const n of [columns, rows])
    if (!Number.isInteger(n) || n < 1 || n > 500) throw new RangeError("Mesh divisions");
  return (
    <g stroke={tone(color)} strokeWidth={0.6} opacity={0.26}>
      {Array.from({ length: columns + 1 }, (_, i) => (
        <line key={i} x1={(i * w) / columns} x2={(i * w) / columns} y2={h} />
      ))}
      {Array.from({ length: rows + 1 }, (_, i) => (
        <line key={i} x2={w} y1={(i * h) / rows} y2={(i * h) / rows} />
      ))}
    </g>
  );
}
export function Axis({
  from,
  to,
  divisions = 0,
  caption,
  color = "muted",
}: {
  from: XY;
  to: XY;
  divisions?: number;
  caption?: string;
  color?: Tone;
}) {
  if (!Number.isInteger(divisions) || divisions < 0 || divisions > 500)
    throw new RangeError("Axis divisions");
  const dx = to[0] - from[0],
    dy = to[1] - from[1],
    length = Math.hypot(dx, dy);
  return (
    <>
      <Arrow from={from} to={to} weight={1.1} head={5} color={color} />
      <Group at={from} turn={(Math.atan2(dy, dx) * 180) / Math.PI}>
        {Array.from({ length: divisions }, (_, i) => (
          <Line
            key={i}
            weight={1}
            color={color}
            from={[(length * i) / divisions, 0]}
            to={[(length * i) / divisions, -3]}
          />
        ))}
      </Group>
      {caption && (
        <Annotation at={[to[0] + (dx ? -7 : 9), to[1] + (dy ? 6 : -11)]} color={color}>
          {caption}
        </Annotation>
      )}
    </>
  );
}
export { Plane as Svg, Point as Marker, Edge as Connector };
