import { z } from "zod/v4";
import { compileCalculation } from "../math-expression";

const str = z.string().max(4000);
const label = z.string().min(1).max(240);
const num = z.number().finite();
const pos = num.positive().max(4096);
const bool = z.boolean();
const color = z.enum(["ink", "muted", "teal", "blue", "amber", "red", "violet"]);
const xy = z.tuple([num, num]);
const xyz = z.tuple([num, num, num]);
const space = num.min(0).max(120);
const gap = space.optional();
const palette = color.optional();
const flow = {
  gap,
  spread: bool.optional(),
  align: z.enum(["start", "center", "end", "stretch", "baseline"]).optional(),
  wrap: bool.optional(),
};
const ink = {
  color: palette,
  fill: palette,
  weight: space.optional(),
  alpha: num.min(0).max(1).optional(),
  dashed: bool.optional(),
};
const quantity = { value: num.nullable(), unit: label.optional(), digits: z.int().min(0).max(12).optional() };
const range = { value: num, label, min: num, max: num, step: pos.optional() };
const choice = {
  label,
  value: str,
  options: z
    .array(z.strictObject({ id: label, label, disabled: bool.optional() }))
    .min(1)
    .max(64),
};
const points = z.array(xy).min(2).max(512);
const sizes = z.int().min(1).max(96);
const action = { label, value: z.union([num, bool, str]), next: z.union([num, bool, str]) };
const link = { from: xy, to: xy, ...ink };
const legend = z.array(z.strictObject({ label, color })).max(64);
const labels = z.strictObject({ play: label, pause: label, speed: label, seek: label, reset: label });
const scale = z.tuple([num, num]).refine((v) => v[1] > v[0]);
const position = z.strictObject({ x: num.min(0).max(100), y: num.min(0).max(100) });
const variable = z.string().regex(/^[a-zA-Z]{1,24}$/);
const formula = z.string().min(1).max(320);
const media = { asset: label, label, start: num.nonnegative().optional(), end: pos.optional() };
const view = { label, initial: z.strictObject({ yaw: num, pitch: num, zoom: pos.max(3) }).optional() };
const matrix = z.array(z.array(num.nullable()).min(1).max(128)).min(1).max(128);
const obj = z.strictObject;

/** Data only. Never forward a spec object, HTML, style or arbitrary event handlers to a DOM element. */
export const shapes = {
  Stack: obj(flow),
  Row: obj(flow),
  Grid: obj({ columns: sizes.optional(), min: pos.optional(), gap }),
  Box: obj({ color: palette, outline: bool.optional(), pad: gap }),
  Card: obj({ color: palette }),
  Overlay: obj({}),
  Rail: obj({ label }),
  Scroll: obj({ label, height: pos.optional() }),
  Spacer: obj({ size: gap }),
  Stripe: obj({ color: palette }),
  Divider: obj({}),
  Text: obj({ text: str, color: palette }),
  Strong: obj({ text: str }),
  Note: obj({ text: str }),
  Heading: obj({ text: label, level: z.int().min(1).max(6).optional() }),
  Label: obj({ text: label }),
  Badge: obj({ text: label, color: palette }),
  Quote: obj({ text: str, source: label.optional() }),
  Code: obj({ text: str, inline: bool.optional() }),
  List: obj({ items: z.array(str).max(128), ordered: bool.optional(), start: z.int().optional() }),
  Math: obj({ tex: str, display: bool.optional() }),
  Op: obj({
    name: z.enum(["max", "min", "lim", "sum", "prod", "int", "sup", "inf"]),
    lower: label.optional(),
    upper: label.optional(),
  }),
  Limit: obj({
    operator: z.enum(["lim", "min", "max", "sup", "inf"]),
    variable: label,
    to: label.optional(),
  }),
  Ref: obj({ text: label, target: label }),
  Table: obj({
    caption: label,
    columns: z.array(label).min(1).max(32),
    rows: z.array(z.array(z.union([str, num])).max(32)).max(150),
  }),
  Value: obj(quantity),
  Unit: obj({ text: label }),
  Metric: obj({ label, ...quantity }),
  MetricGrid: obj({ items: z.array(obj({ label, ...quantity })).max(36) }),
  Delta: obj({ ...quantity, base: num, mode: z.enum(["absolute", "relative", "points"]).optional() }),
  Interval: obj({
    low: num,
    high: num,
    unit: label.optional(),
    approx: bool.optional(),
    digits: quantity.digits,
  }),
  ComparisonBar: obj({
    label,
    ...quantity,
    min: num.max(0).optional(),
    max: num.nonnegative(),
    color: palette,
  }),
  CompositionBar: obj({
    items: z
      .array(obj({ label, color, value: num.nonnegative() }))
      .min(1)
      .max(100),
  }),
  Rating: obj({ label, value: z.int().min(0).nullable(), count: sizes.optional(), color: palette }),
  UnitGrid: obj({
    label,
    total: z.int().min(1).max(1024),
    filled: z.int().min(0),
    columns: sizes.optional(),
    color: palette,
  }),
  Progress: obj({ label, value: num.nonnegative(), total: num.positive(), color: palette }),
  Track: obj({ label: label.optional(), height: space.optional() }),
  Fill: obj({ from: num.optional(), to: num, color: palette, hatched: bool.optional() }),
  Tick: obj({ at: num, label: label.optional() }),
  Indicator: obj({ at: num }),
  Arc: obj({ label, ratio: num.min(0).max(1), size: pos.optional(), color: palette }),
  Slot: obj({ active: bool.optional(), color: palette }),
  Legend: obj({ items: legend }),
  Dot: obj({ color: palette, size: space.optional(), square: bool.optional() }),
  Icon: obj({
    name: z.enum([
      "check",
      "minus",
      "plus",
      "close",
      "info",
      "arrow",
      "play",
      "pause",
      "reset",
      "book",
      "alert",
    ]),
    color: palette,
    label: label.optional(),
    size: pos.optional(),
  }),
  Matrix: obj({ label, data: matrix, min: num, max: num, digits: quantity.digits }),
  Choice: obj(choice),
  Select: obj(choice),
  Tabs: obj(choice),
  Input: obj({
    label,
    value: str,
    placeholder: str.optional(),
    maxLength: z.int().min(1).max(4000).optional(),
  }),
  Entry: obj(range),
  Slider: obj(range),
  Button: obj(action),
  Toggle: obj({ label, value: bool }),
  Check: obj({ label, value: bool }),
  Fold: obj({ label, value: bool }),
  Draggable: obj({ label, value: position, text: label, step: space.optional() }),
  Hotspot: obj({ ...action, position, text: label }),
  Timeline: obj({ label, value: num, duration: num.positive() }),
  Image: obj({ asset: label, alt: label, fit: z.enum(["contain", "cover"]).optional() }),
  Focus: obj({ asset: label, alt: label, close: label }),
  Reserve: obj({ ratio: pos.optional(), busy: bool.optional() }),
  Clip: obj(media),
  Sound: obj(media),
  Time: obj({ start: num.nonnegative(), end: num.optional() }),
  Plane: obj({ label, width: pos.optional(), height: pos.optional(), description: str.optional() }),
  Layer: obj({ name: label.optional(), alpha: ink.alpha }),
  Group: obj({ at: xy.optional(), turn: num.optional(), scale: num.optional(), center: xy.optional() }),
  Rect: obj({ at: xy, w: pos, h: pos, r: space.optional(), ...ink }),
  Circle: obj({ at: xy, r: pos, ...ink }),
  Ellipse: obj({ at: xy, rx: pos, ry: pos, ...ink }),
  Path: obj({ d: str, ...ink }),
  Line: obj(link),
  Arrow: obj({ ...link, head: space.optional() }),
  Region: obj({ points, ...ink }),
  Polygon: obj({ points, ...ink }),
  Polyline: obj({ points, ...ink }),
  CircularArc: obj({ center: xy, r: pos, start: num, end: num, ...ink }),
  Point: obj({ at: xy, r: pos.optional(), color: palette }),
  Vector: obj({ at: xy, delta: xy, factor: num.optional(), ...ink }),
  Pin: obj({ at: xy, color: palette, symbol: label.optional() }),
  Annotation: obj({
    at: xy,
    text: label,
    size: space.optional(),
    align: z.enum(["start", "end", "middle"]).optional(),
    color: palette,
  }),
  Callout: obj({ at: xy, offset: xy, text: label, color: palette }),
  Node: obj({ at: xy, label, radius: pos.optional(), color: palette }),
  Edge: obj({ ...link, trim: space.optional(), directed: bool.optional(), label: label.optional() }),
  Mesh: obj({
    w: pos.optional(),
    h: pos.optional(),
    rows: sizes.optional(),
    columns: sizes.optional(),
    color: palette,
  }),
  Axis: obj({ from: xy, to: xy, divisions: sizes.optional(), caption: label.optional(), color: palette }),
  Curve: obj({
    formula,
    parameters: z.record(variable, num).optional(),
    x: scale,
    y: scale,
    width: pos.optional(),
    height: pos.optional(),
    steps: z.int().min(2).max(1600).optional(),
    ...ink,
  }),
  Surface: obj({ ...view, formula, resolution: z.int().min(2).max(40).optional(), color: palette }),
  Cloud: obj({ ...view, points: z.array(xyz).max(1600), radius: pos.optional(), color: palette }),
  Wave: obj({ formula, labels, duration: pos, x: scale, y: scale, label, color: palette }),
  Carousel: obj({ label, previous: label, next: label }),
};
export type Kind = keyof typeof shapes;
export type Props<K extends Kind> = z.infer<(typeof shapes)[K]>;
export const containers = new Set<Kind>([
  "Stack",
  "Row",
  "Grid",
  "Rail",
  "Scroll",
  "Box",
  "Card",
  "Overlay",
  "Stripe",
  "Fold",
  "Plane",
  "Group",
  "Layer",
  "Arc",
  "Track",
  "Tabs",
  "Carousel",
]);
export const drawing = new Set<Kind>([
  "Layer",
  "Group",
  "Rect",
  "Circle",
  "Ellipse",
  "Path",
  "Line",
  "Arrow",
  "Region",
  "Polygon",
  "Polyline",
  "CircularArc",
  "Point",
  "Vector",
  "Pin",
  "Annotation",
  "Callout",
  "Node",
  "Edge",
  "Mesh",
  "Axis",
  "Curve",
]);
export const controls = new Set<Kind>([
  "Choice",
  "Select",
  "Tabs",
  "Input",
  "Entry",
  "Slider",
  "Button",
  "Toggle",
  "Check",
  "Fold",
  "Draggable",
  "Hotspot",
  "Timeline",
]);
export function calculate(args: Record<string, unknown>) {
  const { formula: expression, ...variables } = args;
  const names = Object.keys(variables);
  if (
    names.length > 16 ||
    !names.every((n) => variable.safeParse(n).success && Number.isFinite(variables[n]))
  )
    throw Error("Invalid calculation inputs");
  const value = compileCalculation(formula.parse(expression), names)(variables as Record<string, number>);
  return Number.isFinite(value) ? value : null;
}
export const functions = { calculate };
export function kindOf(type: string): Kind {
  const name = type.slice(2);
  if (!type.startsWith("OC") || !Object.hasOwn(shapes, name))
    throw Error("Unknown board component: " + type.slice(0, 64));
  return name as Kind;
}
