import { resolveElementProps, validateSpec, type Spec, type PropResolutionContext } from "@json-render/core";
import { z } from "zod/v4";
import { compileCalculation } from "../math-expression";
import { containers, controls, drawing, functions, kindOf, shapes, type Kind } from "./catalog";

const identifier = z
  .string()
  .regex(/^[A-Za-z][A-Za-z0-9_-]{0,79}$/)
  .refine((k) => !Object.hasOwn(Object.prototype, k));
const path = z
  .string()
  .regex(/^\/[A-Za-z][A-Za-z0-9_-]*$/)
  .refine((k) => identifier.safeParse(k.slice(1)).success);
const repeat = z.strictObject({ statePath: path, key: identifier });
const condition = z.strictObject({ $state: path, eq: z.union([z.string(), z.boolean(), z.number()]) });
const element = z.strictObject({
  type: identifier,
  props: z.record(z.string(), z.unknown()),
  children: z.array(identifier).max(160).optional(),
  visible: z.union([condition, z.strictObject({ $item: identifier })]).optional(),
  repeat: repeat.optional(),
});
const tree = z.strictObject({
  root: identifier,
  elements: z.record(identifier, element),
  state: z.record(identifier, z.unknown()).optional(),
});

export function isComposition(data: unknown) {
  if (!data || typeof data !== "object") return false;
  const elements = (data as Spec).elements;
  return (
    !!elements && Object.values(elements).some((e) => typeof e?.type === "string" && e.type.startsWith("OC"))
  );
}
function checkInput(value: unknown, inState = false, depth = 0) {
  if (depth > 32) throw Error("Board data is nested too deeply");
  if (Array.isArray(value)) {
    value.forEach((item) => checkInput(item, inState, depth + 1));
    return;
  }
  if (!value || typeof value !== "object") return;
  for (const [key, v] of Object.entries(value)) {
    if (Object.hasOwn(Object.prototype, key)) throw Error("Invalid property");
    if (key.startsWith("$")) {
      if (inState) throw Error("State must contain literal data");
      switch (key) {
        case "$state":
        case "$bindState":
          path.parse(v);
          break;
        case "$item":
        case "$bindItem":
          identifier.parse(v);
          break;
        case "$index":
          z.literal(true).parse(v);
          break;
        case "$computed":
          z.literal("calculate").parse(v);
          break;
        case "$cond":
          condition.parse(v);
          break;
        case "$then":
        case "$else":
          break;
        default:
          throw Error("Unsupported data binding");
      }
    }
    checkInput(v, inState, depth + 1);
  }
}

function checkValues(type: Kind, props: Record<string, unknown>, children: number) {
  const p = shapes[type].parse(props);
  if (type === "Slider" || type === "Entry") {
    const { min, max, value } = shapes.Slider.parse(props);
    if (!(min < max) || value < min || value > max) throw Error("Input outside range");
  }
  if (type === "Select" || type === "Tabs" || type === "Choice") {
    const { value, options } = shapes.Choice.parse(props);
    if (
      !options.some((o) => o.id === value) ||
      new Set(options.map((o) => o.id)).size !== options.length ||
      (type === "Tabs" && children !== options.length)
    )
      throw Error("Check choices and active value");
  }
  if (type === "Rating") {
    const { count = 5, value } = shapes.Rating.parse(props);
    if (value !== null && value > count) throw Error("Rating exceeds its scale");
  }
  if (type === "Interval" && Number(props.high) < Number(props.low)) throw Error("Reversed interval");
  if (type === "Table") {
    const { rows, columns } = shapes.Table.parse(props);
    if (rows.some((r) => r.length !== columns.length)) throw Error("Missing table cells");
  }
  if ("formula" in p) {
    const names =
      type === "Surface"
        ? ["u", "v"]
        : type === "Wave"
          ? ["x", "t"]
          : ["x", ...Object.keys("parameters" in p ? (p.parameters ?? {}) : {})];
    compileCalculation(p.formula, names);
  }
}

/** Check even hidden branches. The expanded budget includes nested repeats and shared child references. */
export function validateComposition(raw: unknown): Spec {
  if (JSON.stringify(raw).length > 262144) throw Error("Board description is too large");
  const data = tree.parse(raw),
    state = data.state ?? {};
  checkInput(state, true);
  const visited = new Set<string>(),
    active = new Set<string>();
  let budget = 1800,
    work = 30000;
  function walk(id: string, ctx: PropResolutionContext, svg = false) {
    const item = data.elements[id];
    if (!item || active.has(id) || active.size >= 24 || --budget < 0)
      throw Error("Invalid reference, cycle or oversized tree at " + id);
    active.add(id);
    visited.add(id);
    const type = kindOf(item.type);
    if (svg !== drawing.has(type)) throw Error("Expected SVG elements only inside OCPlane: " + id);
    const children = item.children ?? [];
    if ((children.length || item.repeat) && !containers.has(type))
      throw Error("Unexpected children at " + id);
    if (item.visible && "$state" in item.visible && !Object.hasOwn(state, item.visible.$state.slice(1)))
      throw Error("Unknown condition at " + id);
    checkInput(item.props);
    if (controls.has(type)) {
      const binding = item.props.value as { $bindState?: string; $bindItem?: string } | undefined;
      if (!(binding?.$bindState || binding?.$bindItem)) throw Error("Missing write binding at " + id);
    }
    const props = resolveElementProps(item.props, ctx);
    try {
      checkValues(type, props, children.length);
    } catch (e) {
      throw Error(id + " · " + (e instanceof Error ? e.message.slice(0, 220) : "Invalid properties"));
    }
    // Count expanded work for dense graphics and collections, including repeated children.
    work -= Math.ceil(JSON.stringify(props).length / 24);
    if (type === "Surface") work -= (Number(props.resolution ?? 40) + 1) ** 2;
    if (type === "Curve") work -= Number(props.steps ?? 500);
    if (type === "Cloud" || type === "Wave") work -= 1600;
    if (type === "Math") work -= 256;
    if (work < 0) throw Error("Reduce repeated content or plot resolution");
    const childSvg = svg || type === "Plane";
    if (item.repeat) {
      const source = item.repeat.statePath;
      const rows = state[source.slice(1)];
      if (!Array.isArray(rows) || !rows.length || rows.length > 128 || !children.length)
        throw Error("Expected 1–128 records at " + id);
      const keys = new Set();
      for (const [i, entry] of rows.entries()) {
        const key = entry?.[item.repeat.key];
        if (!["string", "number"].includes(typeof key) || keys.has(key))
          throw Error("Missing or duplicate record id at " + id);
        keys.add(key);
        children.forEach((child) =>
          walk(
            child,
            { ...ctx, repeatItem: entry, repeatIndex: i, repeatBasePath: source + "/" + i },
            childSvg,
          ),
        );
      }
    } else children.forEach((child) => walk(child, ctx, childSvg));
    active.delete(id);
  }
  walk(data.root, { stateModel: state, functions });
  if (
    visited.size !== Object.keys(data.elements).length ||
    !validateSpec(data as Spec, { checkOrphans: true }).valid
  )
    throw Error("Unused or invalid elements");
  return data as Spec;
}
