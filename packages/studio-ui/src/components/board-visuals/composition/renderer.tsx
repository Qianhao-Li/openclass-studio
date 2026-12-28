"use client";
import {
  Children,
  Component,
  createContext,
  createElement,
  useContext,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
  type ElementType,
} from "react";
import {
  createStateStore,
  JSONUIProvider,
  Renderer,
  useBoundProp,
  type ComponentRegistry,
  type ComponentRenderProps,
  type StateStore,
} from "@json-render/react";
import type { Spec } from "@json-render/core";
import * as P from "../primitives";

import { functions, shapes, controls, drawing, type Kind, type Props } from "./catalog";
import { validateComposition } from "./validate";
import { watchPlane } from "./plane-labels";
import "../primitives/primitives.css";
import "./composition.css";
import "katex/dist/katex.css";

type Media = Record<string, { src: string; source?: string }>;
const Materials = createContext<Media | undefined>({});
const plain = {
  Stack: P.Stack,
  Row: P.Row,
  Grid: P.Grid,
  Box: P.Box,
  Card: P.Card,
  Overlay: P.Overlay,
  Rail: P.Rail,
  Scroll: P.Scroll,
  Spacer: P.Spacer,
  Stripe: P.Stripe,
  Divider: P.Divider,
  Text: P.Text,
  Strong: P.Strong,
  Heading: P.Heading,
  Note: P.Note,
  Label: P.Label,
  Badge: P.Badge,
  Unit: P.Unit,
  Quote: P.Quote,
  Ref: P.Ref,
  Code: P.Code,
  Math: P.Formula,
  Op: P.Op,
  Limit: P.Limit,
  List: P.List,
  Value: P.Value,
  Metric: P.Metric,
  MetricGrid: P.MetricGrid,
  Delta: P.Delta,
  Interval: P.Interval,
  ComparisonBar: P.ComparisonBar,
  CompositionBar: P.CompositionBar,
  Progress: P.Progress,
  Rating: P.Rating,
  UnitGrid: P.UnitGrid,
  Track: P.Track,
  Fill: P.Fill,
  Slot: P.Slot,
  Indicator: P.Indicator,
  Tick: P.Tick,
  Dot: P.Dot,
  Icon: P.Icon,
  Legend: P.Legend,
  Arc: P.Arc,
  Matrix: P.Matrix,
  Group: P.Group,
  Layer: P.Layer,
  Path: P.Path,
  Rect: P.Rect,
  Circle: P.Circle,
  Ellipse: P.Ellipse,
  Line: P.Line,
  Point: P.Point,
  Polyline: P.Polyline,
  Polygon: P.Polygon,
  CircularArc: P.CircularArc,
  Region: P.Region,
  Arrow: P.Arrow,
  Vector: P.Vector,
  Annotation: P.Annotation,
  Callout: P.Callout,
  Pin: P.Pin,
  Node: P.Node,
  Edge: P.Edge,
  Mesh: P.Mesh,
  Axis: P.Axis,
  Reserve: P.Reserve,
  Time: P.Time,
};
const fields = {
  Slider: P.Slider,
  Entry: P.Entry,
  Choice: P.Choice,
  Select: P.Select,
  Check: P.Check,
  Input: P.Input,
  Toggle: P.Toggle,
  Fold: P.Fold,
};
type Custom = Exclude<Kind, keyof typeof plain | keyof typeof fields>;
function BoardPlane({ children, ...props }: Props<"Plane"> & { children: ReactNode }) {
  const wrapper = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const svg = wrapper.current?.querySelector("svg");
    if (svg) return watchPlane(svg);
  }, [props.width, props.height]);
  return (
    <div ref={wrapper} className="oc-board-plane"
      style={{ "--oc-natural-width": (props.width ?? 280) + "px" } as React.CSSProperties}>
      <P.Plane {...props}>{children}</P.Plane>
    </div>
  );
}
const views: {
  [K in Custom]: (props: Props<K>, children: ReactNode, set: (v: unknown) => void, media: Media) => ReactNode;
} = {
  Plane: (props, children) => <BoardPlane {...props}>{children}</BoardPlane>,
  Table: ({ columns, rows, caption }) => (
    <P.Table caption={caption} columns={columns}>
      {rows.map((row, i) => (
        <tr key={i}>
          {row.map((c, j) =>
            j === 0 ? (
              <P.HeadCell key={j} scope="row">
                {c}
              </P.HeadCell>
            ) : (
              <P.Cell key={j} numeric={typeof c === "number"}>
                {c}
              </P.Cell>
            ),
          )}
        </tr>
      ))}
    </P.Table>
  ),
  Tabs: (props, children, set) => (
    <P.Tabs {...props} onChange={set}>
      {(id) => Children.toArray(children)[props.options.findIndex((o) => o.id === id)]}
    </P.Tabs>
  ),
  Carousel: (props, children) => (
    <P.Carousel {...props} items={Children.toArray(children).map((view, i) => ({ id: String(i), view }))} />
  ),
  Button: ({ label, next }, _, set) => <P.Button onClick={() => set(next)}>{label}</P.Button>,
  Hotspot: ({ label, position, text, value, next }, _, set) => (
    <P.Hotspot position={position} label={label} selected={value === next} onClick={() => set(next)}>
      {text}
    </P.Hotspot>
  ),
  Draggable: ({ label, value, step, text }, _, set) => (
    <P.Draggable position={value} label={label} step={step} onMove={set}>
      {text}
    </P.Draggable>
  ),
  Timeline: ({ value, duration, label }, _, set) => (
    <P.Timeline label={label} time={value} duration={duration} onSeek={set} />
  ),
  Image: ({ asset, ...p }, _, __, media) => <P.Image {...p} src={media[asset]?.src ?? ""} />,
  Focus: ({ asset, alt, close }, _, __, media) => {
    const image = <P.Image src={media[asset]?.src ?? ""} alt={alt} />;
    return (
      <P.Focus label={alt} close={close} trigger={image}>
        {image}
      </P.Focus>
    );
  },
  Clip: ({ asset, ...p }, _, __, media) => <P.Clip {...p} src={media[asset]?.src ?? ""} />,
  Sound: ({ asset, ...p }, _, __, media) => <P.Sound {...p} src={media[asset]?.src ?? ""} />,
  Curve: ({ formula, parameters, ...rest }) => {
    const evaluate = P.Compute(formula, ["x", ...Object.keys(parameters ?? {})]);
    return <P.Curve {...rest} fn={(x) => evaluate({ ...parameters, x })} />;
  },
  Cloud: ({ initial, label, ...props }) => (
    <P.Camera label={label} initial={initial}>
      {(project) => <P.Cloud project={project} {...props} />}
    </P.Camera>
  ),
  Surface: ({ initial, label, formula, ...props }) => {
    const f = P.Compute(formula, ["u", "v"]);
    return (
      <P.Camera label={label} initial={initial}>
        {(project) => (
          <P.Surface project={project} model={(u, v) => [3 * u - 1.5, f({ u, v }), 3 * v - 1.5]} {...props} />
        )}
      </P.Camera>
    );
  },
  Wave: ({ label, duration, labels, x, y, formula, color }) => {
    const f = P.Compute(formula, ["x", "t"]);
    return (
      <div data-oc-wave="">
        <P.Clock duration={duration} loop>
          {(clock) => (
            <P.Stack>
              <P.Plane label={label}>
                <P.Mesh />
                <P.Curve x={x} y={y} fn={(x) => f({ x, t: clock.time })} color={color} />
              </P.Plane>
              <P.Playback clock={clock} labels={labels} />
            </P.Stack>
          )}
        </P.Clock>
      </div>
    );
  },
};

function adapter(name: Kind) {
  return function BoardItem({ element, bindings, children }: ComponentRenderProps) {
    const media = useContext(Materials);
    const [, set] = useBoundProp<unknown>(element.props.value, bindings?.value);
    const parsed = shapes[name].safeParse(element.props);
    if (!parsed.success || (controls.has(name) && !bindings?.value))
      return drawing.has(name) ? null : (
        <span className="bp-error" role="alert">
          — {name}
        </span>
      );
    const props = parsed.data;
    if (Object.hasOwn(plain, name)) {
      const Tag = plain[name as keyof typeof plain] as ElementType;
      if ("text" in props && name !== "Code") {
        const { text, ...rest } = props;
        return createElement(Tag, rest, text);
      }
      return createElement(Tag, props, children);
    }
    if (Object.hasOwn(fields, name))
      return createElement(
        fields[name as keyof typeof fields] as ElementType,
        { ...props, onChange: set },
        children,
      );
    // The component name selects both its strict schema and its corresponding view.
    const view = views[name as Custom] as (
      props: unknown,
      children: ReactNode,
      update: (v: unknown) => void,
      media: Media,
    ) => ReactNode;
    return view(props, children, set, media ?? {});
  };
}
const registry: ComponentRegistry = Object.fromEntries(
  (Object.keys(shapes) as Kind[]).map((name) => ["OC" + name, adapter(name)]),
);
export const compositionNames = Object.keys(registry);
class Boundary extends Component<{ children: ReactNode; fallback: string }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? <p role="alert">{this.props.fallback}</p> : this.props.children;
  }
}

export function Composition({
  document,
  media,
  store: parentStore,
  description,
}: {
  document: Spec;
  media?: Media;
  store?: StateStore;
  description: string;
}) {
  const spec = useMemo(() => validateComposition(document), [document]);
  const [ownStore] = useState(() => createStateStore(structuredClone(spec.state ?? {})));
  return (
    <div className="bp oc-composition">
      <Boundary fallback={description}>
        <Materials.Provider value={media}>
          <JSONUIProvider registry={registry} store={parentStore ?? ownStore} functions={functions}>
            <Renderer registry={registry} spec={spec} />
          </JSONUIProvider>
        </Materials.Provider>
      </Boundary>
    </div>
  );
}
