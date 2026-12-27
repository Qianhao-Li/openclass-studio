import { useId, useRef, useState, type ReactNode } from "react";
import { Euler, Vector3 } from "three";
import { type Tone, tone } from "./content";
import { type XY, type Ink, Path, Plane, Group, Point } from "./drawing";

export type Domain = readonly [number, number];
type Fn = (x: number) => number;
export function Sample(fn: Fn, [from, to]: Domain, steps = 160): XY[] {
  if (
    !(from < to) ||
    ![from, to].every(Number.isFinite) ||
    !Number.isInteger(steps) ||
    steps < 1 ||
    steps > 8192
  )
    throw new RangeError("Invalid sampling range");
  return Array.from({ length: steps + 1 }, (_, i) => {
    const x = from + (to - from) * (i / steps);
    return [x, fn(x)] as const;
  });
}
/** Break the polyline at holes, including poles between samples that cross the entire viewport. */
export function curvePath(fn: Fn, x: Domain, y: Domain, width: number, height: number, steps?: number) {
  const span = y[1] - y[0];
  if (!(span > 0) || !Number.isFinite(span)) throw new RangeError("Invalid vertical range");
  let d = "",
    previous: XY | undefined;
  for (const point of Sample(fn, x, steps)) {
    const [u, v] = point;
    if (!Number.isFinite(v)) {
      previous = undefined;
      continue;
    }
    let connect = !!previous;
    if (previous && Math.abs(previous[1] - v) > span * 0.55) {
      const middle = fn((u + previous[0]) / 2);
      const outsideTogether = (previous[1] > y[1] && v > y[1]) || (previous[1] < y[0] && v < y[0]);
      if (
        !Number.isFinite(middle) ||
        (!outsideTogether && Math.abs(middle - (previous[1] + v) / 2) > span * 0.25)
      )
        connect = false;
    }
    const px = (width * (u - x[0])) / (x[1] - x[0]);
    const py = (height * (y[1] - v)) / span;
    d += (connect ? "L" : "M") + px.toFixed(3) + "," + Math.min(1e5, Math.max(-1e5, py)).toFixed(3);
    previous = point;
  }
  return d;
}
export function Curve({
  fn,
  x,
  y,
  width = 280,
  height = 144,
  steps,
  ...ink
}: Ink & { fn: Fn; x: Domain; y: Domain; width?: number; height?: number; steps?: number }) {
  const id = useId();
  return (
    <>
      <defs>
        <clipPath id={id}>
          <rect width={width} height={height} />
        </clipPath>
      </defs>
      <g clipPath={"url(#" + id + ")"}>
        <Path d={curvePath(fn, x, y, width, height, steps)} {...ink} />
      </g>
    </>
  );
}
export type XYZ = readonly [number, number, number];
export type Projection = { point: (v: XYZ) => XYZ };
export type View = { yaw: number; pitch: number; zoom: number };
export function projection({ yaw, pitch, zoom }: View, scale = 42): Projection {
  const rotation = new Euler(pitch, yaw, 0, "XYZ");
  return {
    point(coords) {
      const p = new Vector3(...coords).applyEuler(rotation);
      return [140 + scale * zoom * p.x, 72 - scale * zoom * p.y, p.z] as const;
    },
  };
}
export function Camera({
  children,
  label,
  initial = { yaw: -0.45, pitch: 0.54, zoom: 1 },
  onMove,
}: {
  children: (project: Projection) => ReactNode;
  label: string;
  initial?: View;
  onMove?: (v: View) => void;
}) {
  const [view, set] = useState(initial);
  const origin = useRef<{ x: number; y: number; view: View } | null>(null);
  function change(yaw: number, pitch: number, zoom: number) {
    const next = {
      yaw,
      pitch: Math.min(Math.PI / 2, Math.max(-Math.PI / 2, pitch)),
      zoom: Math.max(0.3, Math.min(3, zoom)),
    };
    set(next);
    onMove?.(next);
  }
  return (
    <div
      className="bp-camera"
      role="group"
      tabIndex={0}
      aria-label={label}
      onKeyDown={(e) => {
        const { yaw, pitch, zoom } = view;
        const commands: Record<string, () => void> = {
          ArrowRight: () => change(yaw + 0.16, pitch, zoom),
          ArrowLeft: () => change(yaw - 0.16, pitch, zoom),
          ArrowUp: () => change(yaw, pitch + 0.16, zoom),
          ArrowDown: () => change(yaw, pitch - 0.16, zoom),
          "+": () => change(yaw, pitch, zoom * 1.1),
          "-": () => change(yaw, pitch, zoom / 1.1),
          Home: () => change(initial.yaw, initial.pitch, initial.zoom),
        };
        if (Object.hasOwn(commands, e.key)) {
          e.preventDefault();
          commands[e.key]();
        }
      }}
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId);
        origin.current = { x: e.clientX, y: e.clientY, view };
      }}
      onLostPointerCapture={() => {
        origin.current = null;
      }}
      onPointerMove={(e) => {
        const start = origin.current;
        if (!start || !e.currentTarget.hasPointerCapture(e.pointerId)) return;
        change(
          start.view.yaw + (e.clientX - start.x) * 0.016,
          start.view.pitch + (e.clientY - start.y) * 0.016,
          start.view.zoom,
        );
      }}
      onDoubleClick={() => change(initial.yaw, initial.pitch, initial.zoom)}
    >
      <Plane label={label}>{children(projection(view))}</Plane>
    </div>
  );
}
export function Surface({
  model,
  project,
  resolution = 14,
  color = "teal",
}: {
  model: (u: number, v: number) => XYZ;
  project: Projection;
  resolution?: number;
  color?: Tone;
}) {
  const n = resolution;
  if (!Number.isInteger(n) || n < 1 || n > 80) throw new RangeError("Invalid mesh");
  const pts = Array.from({ length: n + 1 }, (_, i) =>
    Array.from({ length: n + 1 }, (_, j) => project.point(model(i / n, j / n))),
  );
  const faces = [];
  for (let i = 0; i < n; i++)
    for (let j = 0; j < n; j++) {
      const corners = [pts[i][j], pts[i + 1][j], pts[i + 1][j + 1], pts[i][j + 1]];
      if (corners.some((c) => !c.every(Number.isFinite))) continue;
      faces.push({
        key: i * n + j,
        z: corners.reduce((s, p) => s + p[2], 0) / 4,
        y: corners[0][1],
        points: corners.map(([x, y]) => [x, y] as const),
      });
    }
  return (
    <Group>
      {faces
        .sort((a, b) => a.z - b.z)
        .map((f) => (
          <g
            key={f.key}
            fill={`color-mix(in srgb, ${tone(color)} ${Math.max(8, Math.min(80, f.y * 0.49))}%, var(--bp-card))`}
          >
            <polygon
              stroke={tone(color)}
              strokeWidth=".58"
              points={f.points.map((pt) => pt.join(",")).join(" ")}
            />
          </g>
        ))}
    </Group>
  );
}
export function Cloud({
  points,
  project,
  radius = 1.7,
  color = "blue",
}: {
  points: readonly XYZ[];
  project: Projection;
  radius?: number;
  color?: Tone;
}) {
  return (
    <Group>
      {points
        .map((p) => project.point(p))
        .map(([x, y, z], i) => [x, y, z, i] as const)
        .filter((p) => p.every(Number.isFinite))
        .sort((a, b) => a[2] - b[2])
        .map(([x, y, z, i]) => (
          <Point key={i} at={[x, y]} color={color} r={radius * Math.max(0.35, Math.min(1.8, 1 + z * 0.34))} />
        ))}
    </Group>
  );
}
