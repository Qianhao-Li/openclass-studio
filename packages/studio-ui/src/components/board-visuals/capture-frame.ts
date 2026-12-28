import { readablePlot } from "./composition/plot-equation";
import { captureView } from "./capture-view";
import { captureMessage, readableView } from "./reading-snapshot";
import { installFunctionProbe } from "./function-probe";

type Config = {
  channel?: string;
  spec?: { engine?: string; dimension?: string; payload?: { root?: unknown; elements?: unknown } };
};
const scope = window as Window & { __OC_BOARD__?: Config; __OC_CONFIG?: Config };
const config = scope.__OC_BOARD__ || scope.__OC_CONFIG;
// The drawing buffer normally expires when the browser composites the frame. A course
// with a WebGL surface needs its actual camera view, including older archived runtimes.
const spec = config?.spec;
if (spec?.engine === "json-render" && spec.payload?.elements) spec.payload = readablePlot(spec.payload);
if (
  spec?.engine === "map" ||
  spec?.dimension === "3d" ||
  (spec?.engine === "json-render" && spec.payload?.elements)
) {
  const get = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function (
    this: HTMLCanvasElement,
    kind: string,
    options?: unknown,
  ) {
    if (kind === "webgl" || kind === "webgl2" || kind === "experimental-webgl") {
      return Reflect.apply(get, this, [
        kind,
        { ...(options as object), preserveDrawingBuffer: true },
      ]);
    }
    return Reflect.apply(get, this, [kind, options]);
  } as typeof get;
}
const root = () =>
  document.getElementById("board-component") ||
  document.querySelector<HTMLElement>("main[data-oc-layout]") ||
  document.body;
if (spec?.engine === "parameter") installFunctionProbe(root(), spec.payload);
Object.assign(window, { __ocReadView: () => captureView(root(), false) });
window.addEventListener("message", (e) => {
  if (
    e.source !== parent ||
    e.data?.type !== captureMessage ||
    !e.ports[0] ||
    (config?.channel && config.channel !== e.data.channel)
  )
    return;
  const port = e.ports[0];
  void captureView(root(), e.data.image === true)
    .then(
      (view) => port.postMessage(view),
      () => port.postMessage({ text: "", incomplete: true }),
    )
    .finally(() => port.close());
});
if (config?.channel) {
  let timer = 0;
  const publish = () => {
    clearTimeout(timer);
    timer = window.setTimeout(() => {
      parent.postMessage(
        { channel: config.channel, type: "board_reading", view: readableView(root()) },
        "*",
      );
    }, 32);
  };
  for (const event of ["input", "change", "click", "keyup", "pointerup"])
    document.addEventListener(event, publish, true);
  window.addEventListener("load", publish, { once: true });
}
