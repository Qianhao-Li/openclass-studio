import { Fragment, useEffect, useSyncExternalStore, useState, type ReactNode } from "react";
import { Button, Slider, Select } from "./controls";
import { Row, Icon } from "./content";
export { compileCalculation as Compute } from "../math-expression";

export function Repeat<T>({
  items,
  identify,
  children,
}: {
  items: readonly T[];
  identify: (item: T) => string | number;
  children: (item: T, index: number) => ReactNode;
}) {
  return (
    <>
      {items.map((item, index) => (
        <Fragment key={identify(item)}>{children(item, index)}</Fragment>
      ))}
    </>
  );
}
export function When({
  test,
  children,
  otherwise = null,
}: {
  test: boolean;
  children: ReactNode;
  otherwise?: ReactNode;
}) {
  return <>{test ? children : otherwise}</>;
}

export function Key(...parts: readonly (number | string)[]) {
  if (!parts.length || parts.some((part) => (typeof part === "number" ? !Number.isFinite(part) : !part)))
    throw new TypeError("Nonempty identifier expected");
  return JSON.stringify(parts);
}
export function Rule<T>(cases: Readonly<Record<string, T>>, key: string, fallback: T): T {
  return Object.hasOwn(cases, key) ? cases[key] : fallback;
}
type Scalar = number | string | boolean | null;
export type Fields = Record<string, Scalar>;
export type Snapshot<T> = { readonly key: string; readonly revision: number; readonly values: Readonly<T> };
export type Patch<T> = { readonly key: string; readonly revision: number; readonly values: Partial<T> };
export type Action<T> = { type: "set"; field: keyof T; value: T[keyof T] } | { type: "reset" };

/** One caller-owned store per reading instance. No global registry or implicit persistence. */
export function Scope<T extends Fields>(key: string, initial: T) {
  const defaults = Object.freeze({ ...initial });
  function valid(values: Partial<T>) {
    return Object.entries(values).every(
      ([name, v]) =>
        Object.hasOwn(defaults, name) &&
        typeof v === typeof defaults[name] &&
        (v === null || typeof v === "boolean" || typeof v === "string" || Number.isFinite(v)),
    );
  }
  if (!key || !valid(defaults)) throw new TypeError("Invalid initial fields");
  let current: Snapshot<T> = Object.freeze({ key, revision: 0, values: defaults });
  const listeners = new Set<() => void>();
  function apply(p: Patch<T>) {
    if (p.key !== key || p.revision !== current.revision || !valid(p.values)) return false;
    current = Object.freeze({
      key,
      revision: current.revision + 1,
      values: Object.freeze({ ...current.values, ...p.values }) as Readonly<T>,
    });
    for (const f of listeners) f();
    return true;
  }
  return {
    read: () => current,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    apply,
    dispatch(a: Action<T>) {
      return apply({
        key,
        revision: current.revision,
        values: a.type === "reset" ? defaults : ({ [a.field]: a.value } as Partial<T>),
      });
    },
  };
}
export type LocalState<T extends Fields> = ReturnType<typeof Scope<T>>;
export function Snapshot<T extends Fields>(scope: LocalState<T>) {
  return scope.read();
}
export function Patch<T extends Fields>(scope: LocalState<T>, patch: Patch<T>) {
  return scope.apply(patch);
}
export function Action<T extends Fields, K extends keyof T>(scope: LocalState<T>, field: K, value: T[K]) {
  return scope.dispatch({ type: "set", field, value });
}
export function Reset<T extends Fields>(scope: LocalState<T>) {
  return scope.dispatch({ type: "reset" });
}
export function State<T extends Fields>({
  id,
  initial,
  children,
}: {
  id: string;
  initial: T;
  children: (model: LocalState<T>) => ReactNode;
}) {
  return (
    <Local key={id} id={id} initial={initial}>
      {children}
    </Local>
  );
}
function Local<T extends Fields>({
  id,
  initial,
  children,
}: {
  id: string;
  initial: T;
  children: (model: LocalState<T>) => ReactNode;
}) {
  const [model] = useState(() => Scope(id, initial));
  return <>{children(model)}</>;
}
export function Bind<T extends Fields>({
  scope,
  children,
}: {
  scope: LocalState<T>;
  children: (values: Readonly<T>, revision: number) => ReactNode;
}) {
  const s = useSyncExternalStore(scope.subscribe, scope.read, scope.read);
  return <>{children(s.values, s.revision)}</>;
}
export function Step(progress: number, count: number) {
  if (!Number.isInteger(count) || count < 1 || !Number.isFinite(progress))
    throw new RangeError("Invalid stage");
  const t = Math.max(0, Math.min(1, progress)) * count;
  const index = Math.min(count - 1, Math.floor(t));
  return { index, local: t - index };
}
export type Playhead = {
  time: number;
  duration: number;
  rate: number;
  playing: boolean;
  seek: (seconds: number) => void;
  speed: (rate: number) => void;
  play: (on: boolean) => void;
  reset: () => void;
};
export function useClock(duration: number, loop = false): Playhead {
  if (!Number.isFinite(duration) || duration <= 0) throw new RangeError("Invalid duration");
  const [time, setTime] = useState(0);
  const [rate, speed] = useState(1);
  const [playing, setPlaying] = useState(false);
  const elapsed = Math.min(time, duration);
  const active = playing && (loop || elapsed < duration);
  useEffect(() => {
    if (!active) return;
    let frame = 0;
    let prior = performance.now();
    function tick(now: number) {
      const seconds = (Math.max(0, now - prior) * rate) / 1000;
      prior = now;
      setTime((t) => (loop ? (t + seconds) % duration : Math.min(duration, t + seconds)));
      frame = requestAnimationFrame(tick);
    }
    const restart = () => {
      prior = performance.now();
    };
    document.addEventListener("visibilitychange", restart);
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("visibilitychange", restart);
    };
  }, [active, duration, loop, rate]);
  return {
    time: elapsed,
    duration,
    rate,
    playing: active,
    speed: (r) => {
      if (r > 0 && Number.isFinite(r)) speed(r);
    },
    seek: (s) => {
      if (Number.isFinite(s)) {
        setTime(Math.max(0, Math.min(duration, s)));
        if (!active) setPlaying(false);
      }
    },
    play: (on) => {
      if (on && elapsed >= duration) setTime(0);
      setPlaying(on);
    },
    reset: () => {
      setTime(0);
      speed(1);
      setPlaying(false);
    },
  };
}
export function Clock({
  duration,
  loop,
  children,
}: {
  duration: number;
  loop?: boolean;
  children: (value: Playhead) => ReactNode;
}) {
  const clock = useClock(duration, loop);
  return <>{children(clock)}</>;
}
export function Playback({
  clock,
  labels,
}: {
  clock: Playhead;
  labels: { play: string; pause: string; reset: string; speed: string; seek: string };
}) {
  const { playing, play, rate, time, duration, reset } = clock;
  return (
    <Row gap={6}>
      <Button label={playing ? labels.pause : labels.play} onClick={() => play(!playing)}>
        <Icon name={playing ? "pause" : "play"} />
      </Button>
      <Slider
        label={labels.seek}
        min={0}
        max={duration}
        value={time}
        step={duration / 1000}
        onChange={clock.seek}
      />
      <Select
        label={labels.speed}
        options={[0.25, 0.5, 1, 2, 4].map((n) => ({ id: String(n), label: n + "×" }))}
        value={String(rate)}
        onChange={(s) => clock.speed(Number(s))}
      />
      <Button label={labels.reset} onClick={reset}>
        <Icon name="reset" />
      </Button>
    </Row>
  );
}
/** A trusted caller supplies the model. No parsing of scripts or mutable scene globals. */
export function Scene<T, F>({
  input,
  model,
  children,
}: {
  input: T;
  model: (input: T) => F;
  children: (value: F) => ReactNode;
}) {
  return <div className="bp-scene">{children(model(input))}</div>;
}
