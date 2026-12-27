import {
  crossings,
  functionProbe,
  probeValue,
  sampleCurve,
  type CurveProbe,
} from "./function-probe-model";

const svgNS = "http://www.w3.org/2000/svg";
let sequence = 0;
const colors = ["#3b82c4", "#cc7928", "#208c72", "#9b70bd"];
const vocab = {
  zh: {
    graph: "函数图像",
    pair: "比较两条曲线",
    gap: "差值函数",
    crossings: "图中交点",
    roots: "图中零点",
    same: "两条曲线在这里相交",
    above: "第一条曲线在上方",
    below: "第一条曲线在下方",
    missing: "此处无定义",
  },
  en: {
    graph: "Function graph",
    pair: "Compare curves",
    gap: "Difference function",
    crossings: "Intersections shown",
    roots: "Zeros shown",
    same: "The curves meet here",
    above: "The first curve is above",
    below: "The first curve is below",
    missing: "Undefined here",
  },
  fr: {
    graph: "Graphe de la fonction",
    pair: "Comparer les courbes",
    gap: "Fonction différence",
    crossings: "Intersections visibles",
    roots: "Zéros visibles",
    same: "Les courbes se croisent ici",
    above: "La première courbe est au-dessus",
    below: "La première courbe est en dessous",
    missing: "Non défini ici",
  },
};

function svg(
  tag: string,
  attrs: Record<string, number | string>,
  parent: Element,
  label?: string,
) {
  const element = document.createElementNS(svgNS, tag);
  for (const [k, v] of Object.entries(attrs))
    element.setAttribute(k, String(v));
  if (label !== undefined) element.textContent = label;
  parent.append(element);
  return element;
}
function html<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  parent: HTMLElement,
  className?: string,
) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  parent.append(el);
  return el;
}

function ticks(min: number, max: number, count: number) {
  const raw = (max - min) / count,
    power = 10 ** Math.floor(Math.log10(raw)),
    n = raw / power;
  const step = (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * power;
  if (!Number.isFinite(step) || step <= 0) return [];
  const first = Math.ceil(min / step);
  return Array.from({ length: count + 2 }, (_, i) => (first + i) * step).filter(
    (n) => Number.isFinite(n) && n <= max + step * 1e-8,
  );
}

function attach(
  container: HTMLElement,
  slider: HTMLInputElement,
  model: CurveProbe,
  signal?: AbortSignal,
) {
  if (container.querySelector("[data-function-probe]")) return;
  const figure = document.createElement("figure");
  figure.dataset.functionProbe = "";
  figure.style.cssText =
    "margin:0 0 .8rem;min-width:0;color:inherit;font:inherit";
  // The slider stays in its original renderer. Its value is the sole cursor state.
  container.prepend(figure);
  const language = document.documentElement.lang || navigator.language || "en";
  const text =
    vocab[
      /[\u3400-\u9fff]/.test(slider.getAttribute("aria-label") || "") ||
      language.startsWith("zh")
        ? "zh"
        : language.startsWith("fr")
          ? "fr"
          : "en"
    ];
  const toolbar = html("div", figure);
  toolbar.style.cssText = "display:flex;gap:5px;flex-wrap:wrap;margin:0 0 8px";
  const chart = document.createElementNS(svgNS, "svg");
  chart.setAttribute("role", "img");
  chart.setAttribute("aria-label", text.graph);
  chart.style.cssText =
    "display:block;width:100%;height:auto;overflow:hidden;font:12px ui-sans-serif,system-ui,sans-serif;color:inherit;touch-action:pan-y";
  figure.append(chart);
  const legend = html("div", figure);
  legend.style.cssText =
    "display:flex;flex-wrap:wrap;gap:4px 20px;align-items:center;margin:7px 0 0";
  const cue = html("div", figure);
  cue.style.cssText = "font-size:.9em;line-height:1.5;margin-top:4px";
  const landmarks = html("div", figure);
  landmarks.style.cssText = "font-size:.85em;line-height:1.5;opacity:.8";
  const id = "oc-probe-" + ++sequence;
  let difference = false,
    width = 0,
    previousScale = "",
    px = (x: number) => x,
    py = (y: number) => y;
  let markers: SVGElement[] = [],
    levels: SVGElement[] = [],
    outputs: HTMLElement[] = [],
    guide: SVGElement,
    vector: SVGElement;
  const sampled = model.curves.map((c) => sampleCurve(c, model.min, model.max));
  const gapSamples = model.difference
    ? [sampleCurve(model.difference, model.min, model.max)]
    : undefined;
  function extent(plots: ReturnType<typeof sampleCurve>[]) {
    const all = plots
      .flatMap((points) => points.map((p) => p.y))
      .filter((v) => Number.isFinite(v) && Math.abs(v) <= 1e300)
      .sort((a, b) => a - b);
    if (!all.length) return [-1, 1];
    const lo = all[Math.floor((all.length - 1) * 0.01)],
      hi = all[Math.ceil((all.length - 1) * 0.99)];
    const typical = hi - lo;
    // Keep ordinary endpoints in view while preventing poles from flattening the useful range.
    return [
      lo - all[0] > typical * 4 ? lo : all[0],
      all[all.length - 1] - hi > typical * 4 ? hi : all[all.length - 1],
    ];
  }
  const curveExtent = extent(sampled),
    gapExtent = gapSamples && extent(gapSamples);
  const xs = model.difference
    ? crossings(model.difference.evaluate, model.min, model.max)
    : model.curves.length === 1
      ? crossings(model.curves[0].evaluate, model.min, model.max)
      : [];
  const clipId = id + "-clip";
  const modes: HTMLButtonElement[] = [];
  if (model.difference) {
    for (const [i, title] of [text.pair, text.gap].entries()) {
      const b = html("button", toolbar);
      b.type = "button";
      b.textContent = title;
      b.style.cssText =
        "color:inherit;font:inherit;font-size:.85em;padding:4px 10px;border:1px solid currentColor;border-radius:6px;cursor:pointer";
      b.addEventListener("click", () => {
        difference = Boolean(i);
        previousScale = "";
        paint();
      });
      modes.push(b);
    }
  } else toolbar.hidden = true;
  const format = (v: number) => probeValue(v, model.digits);
  const coordinate = (x: number, y: number) =>
    "(" + format(x) + ", " + format(y) + ")";
  const curves = () =>
    difference && model.difference ? [model.difference] : model.curves;
  function paint() {
    if (signal?.aborted) return;
    const x = slider.valueAsNumber,
      active = curves(),
      values = active.map((c) => c.evaluate(x));
    const plots = difference && gapSamples ? gapSamples : sampled;
    const measured = Math.round(figure.getBoundingClientRect().width);
    width = Math.max(236, Math.min(1200, measured || 600));
    const height =
      width < 440 ? 220 : Math.min(320, Math.max(230, Math.round(width * 0.4)));
    const left = 48,
      right = width - 15,
      top = 18,
      bottom = height - 31;
    const [low, high] = difference && gapExtent ? gapExtent : curveExtent;
    const selected = values.filter(
      (v) => Number.isFinite(v) && Math.abs(v) <= 1e300,
    );
    const lower = Math.min(0, low, ...selected),
      upper = Math.max(0, high, ...selected);
    const span = upper - lower || Math.max(1, Math.abs(lower) * 0.2),
      pad = span * 0.09;
    const yMin = lower - pad,
      yMax = upper + pad;
    const xMin = model.min,
      xMax = model.max;
    const rangeKey = [width, difference, yMin, yMax].join("|");
    if (rangeKey !== previousScale) {
      previousScale = rangeKey;
      chart.replaceChildren();
      chart.setAttribute("viewBox", "0 0 " + width + " " + height);
      px = (v) => left + ((v - xMin) / (xMax - xMin)) * (right - left);
      py = (v) => bottom - ((v - yMin) / (yMax - yMin)) * (bottom - top);
      const defs = svg("defs", {}, chart),
        clip = svg("clipPath", { id: clipId }, defs);
      svg(
        "rect",
        { x: left, y: top, width: right - left, height: bottom - top },
        clip,
      );
      for (const v of ticks(yMin, yMax, 5)) {
        const y = py(v);
        svg(
          "line",
          {
            x1: left,
            y1: y,
            x2: right,
            y2: y,
            stroke: "currentColor",
            opacity: v === 0 ? 0.5 : 0.14,
          },
          chart,
        );
        svg(
          "text",
          { x: left - 7, y: y + 4, "text-anchor": "end", fill: "currentColor" },
          chart,
          probeValue(v, 4),
        );
      }
      const xticks = ticks(xMin, xMax, width < 420 ? 4 : 7);
      if (xticks.length && px(xticks[0]) - left > 43) xticks.unshift(xMin);
      for (const v of xticks) {
        const at = px(v);
        svg(
          "line",
          {
            x1: at,
            y1: top,
            x2: at,
            y2: bottom,
            stroke: "currentColor",
            opacity: 0.1,
          },
          chart,
        );
        svg(
          "text",
          {
            x: at,
            y: bottom + 17,
            "text-anchor": "middle",
            fill: "currentColor",
          },
          chart,
          probeValue(v, 4),
        );
      }
      svg(
        "line",
        {
          x1: px(Math.min(xMax, Math.max(xMin, 0))),
          y1: top,
          x2: px(Math.min(xMax, Math.max(xMin, 0))),
          y2: bottom,
          stroke: "currentColor",
          opacity: 0.43,
        },
        chart,
      );
      svg(
        "text",
        { x: left - 15, y: top - 3, fill: "currentColor" },
        chart,
        "y",
      );
      svg(
        "text",
        { x: right, y: height - 3, fill: "currentColor", "text-anchor": "end" },
        chart,
        "x",
      );
      const curvesGroup = svg(
        "g",
        { "clip-path": "url(#" + clipId + ")" },
        chart,
      );
      plots.forEach((points, i) => {
        let d = "",
          lastY = NaN,
          lastX = 0;
        for (const point of points) {
          if (!Number.isFinite(point.y)) {
            lastY = NaN;
            continue;
          }
          const y = py(point.y);
          if (!Number.isFinite(y)) {
            lastY = NaN;
            continue;
          }
          let move = !Number.isFinite(lastY);
          if (!move && Math.abs(y - lastY) > height * 0.65) {
            const mid = py(active[i].evaluate((point.x + lastX) / 2));
            if (
              !Number.isFinite(mid) ||
              Math.abs(mid - (y + lastY) / 2) > height * 0.45
            )
              move = true;
          }
          d +=
            (move ? "M" : "L") +
            px(point.x).toFixed(2) +
            " " +
            Math.max(-height * 3, Math.min(height * 4, y)).toFixed(2);
          lastY = y;
          lastX = point.x;
        }
        svg(
          "path",
          {
            d,
            stroke: colors[i],
            "stroke-width": 2.5,
            fill: "none",
            "stroke-linejoin": "round",
            "data-probe-curve": i,
            ...(i === 1 ? { "stroke-dasharray": "7 3" } : {}),
          },
          curvesGroup,
        );
      });
      for (const root of xs) {
        const y = active[0].evaluate(root);
        if (!Number.isFinite(y)) continue;
        svg(
          "circle",
          {
            cx: px(root),
            cy: py(y),
            r: 3.2,
            fill: "none",
            stroke: "currentColor",
            "stroke-width": 1.4,
            "data-probe-crossing": format(root),
          },
          curvesGroup,
        );
      }
      guide = svg(
        "line",
        {
          y1: top,
          y2: bottom,
          "stroke-dasharray": "3 3",
          stroke: "currentColor",
          opacity: 0.6,
        },
        curvesGroup,
      );
      vector = svg(
        "line",
        { stroke: "currentColor", "stroke-width": 2, opacity: 0.7 },
        curvesGroup,
      );
      levels = active.map((_, i) =>
        svg(
          "line",
          {
            x1: left,
            stroke: colors[i],
            "stroke-dasharray": "2 4",
            opacity: 0.6,
          },
          curvesGroup,
        ),
      );
      markers = active.map((_, i) =>
        svg(
          "circle",
          {
            r: i === 1 ? 6.8 : 4.5,
            fill: i === 1 ? "none" : colors[i],
            stroke: i === 1 ? colors[i] : "currentColor",
            "stroke-width": 1.6,
            "data-probe-point": i,
          },
          curvesGroup,
        ),
      );
      legend.replaceChildren();
      outputs = active.map((c, i) => {
        const item = html("span", legend);
        item.style.cssText =
          "display:inline-flex;gap:.4em;align-items:baseline;font-size:.91em;overflow-wrap:anywhere";
        const swatch = html("span", item);
        swatch.textContent = i === 1 ? "◯" : "●";
        swatch.style.color = colors[i];
        swatch.setAttribute("aria-hidden", "true");
        const t = html("span", item);
        t.textContent = c.label;
        const read = html("strong", item);
        read.style.fontVariantNumeric = "tabular-nums";
        return read;
      });
      modes.forEach((b, i) => {
        const on = Boolean(i) === difference;
        b.setAttribute("aria-pressed", String(on));
        b.style.background = on ? "rgba(110,145,170,.2)" : "transparent";
      });
      landmarks.textContent =
        xs.length && xs.length <= 8
          ? (model.difference && !difference ? text.crossings : text.roots) +
            "  " +
            xs.map((v) => coordinate(v, active[0].evaluate(v))).join(" · ")
          : "";
    }
    guide.setAttribute("x1", String(px(x)));
    guide.setAttribute("x2", String(px(x)));
    vector.setAttribute(
      "visibility",
      !difference &&
        model.difference &&
        values.slice(0, 2).every(Number.isFinite)
        ? "visible"
        : "hidden",
    );
    if (values.length >= 2 && values.slice(0, 2).every(Number.isFinite)) {
      vector.setAttribute("x1", String(px(x)));
      vector.setAttribute("x2", String(px(x)));
      vector.setAttribute("y1", String(py(values[0])));
      vector.setAttribute("y2", String(py(values[1])));
    }
    values.forEach((y, i) => {
      const point = markers[i],
        valid = Number.isFinite(y) && Number.isFinite(py(y));
      point.setAttribute("visibility", valid ? "visible" : "hidden");
      levels[i].setAttribute("visibility", valid ? "visible" : "hidden");
      if (valid) {
        levels[i].setAttribute("x2", String(px(x)));
        levels[i].setAttribute("y1", String(py(y)));
        levels[i].setAttribute("y2", String(py(y)));
      }
      point.setAttribute("data-x", String(x));
      point.setAttribute("data-y", valid ? String(y) : "");
      if (valid) {
        point.setAttribute("cx", String(px(x)));
        point.setAttribute("cy", String(py(y)));
      }
      outputs[i].textContent = valid ? coordinate(x, y) : text.missing;
    });
    const gap = model.difference
      ? model.curves.every((c) => Number.isFinite(c.evaluate(x)))
        ? model.difference.evaluate(x)
        : NaN
      : undefined;
    cue.textContent =
      gap === undefined
        ? ""
        : !Number.isFinite(gap)
          ? text.missing
          : "Δy = " +
            format(gap) +
            " · " +
            (gap === 0 ? text.same : gap > 0 ? text.above : text.below);
    const reading = [
      text.graph,
      ...active.map((c, i) => c.label + " " + outputs[i].textContent),
      cue.textContent,
      landmarks.textContent,
    ]
      .filter(Boolean)
      .join("\n");
    figure.setAttribute("data-oc-outline", reading);
    chart.setAttribute("aria-label", reading);
  }
  // Compile and sample once. Moving the slider normally moves just the cursor and its labels.
  paint();
  slider.addEventListener("input", paint, { signal });
  slider.addEventListener("change", paint, { signal });
  const observer = new ResizeObserver(() => {
    if (
      figure.isConnected &&
      Math.round(figure.getBoundingClientRect().width) !== width
    )
      paint();
  });
  observer.observe(figure);
  signal?.addEventListener("abort", () => observer.disconnect(), {
    once: true,
  });
}

export function installFunctionProbe(
  root: HTMLElement,
  payload: unknown,
  signal?: AbortSignal,
) {
  let model: CurveProbe | undefined;
  try {
    model = functionProbe(payload);
  } catch {
    return;
  }
  if (!model || signal?.aborted) return;
  const install = () => {
    const slider = root.querySelector<HTMLInputElement>(
      '.oc-parameter input[type="range"]',
    );
    const container = slider?.closest<HTMLElement>(".oc-parameter");
    if (
      !slider ||
      !container ||
      Number(slider.min) !== model.min ||
      Number(slider.max) !== model.max
    )
      return false;
    attach(container, slider, model, signal);
    return true;
  };
  if (install()) return;
  const wait = new MutationObserver(() => {
    if (install()) wait.disconnect();
  });
  wait.observe(root, { childList: true, subtree: true });
  signal?.addEventListener("abort", () => wait.disconnect(), { once: true });
}
