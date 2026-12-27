"use client";

import { useEffect, useRef } from "react";
import * as echarts from "echarts";
import { chartReading } from "./chart-reading";
import { object, type VisualProps } from "./types";

export default function DataChart({ spec }: VisualProps) {
  const container = useRef<HTMLDivElement>(null);
  const option = object(spec.payload);
  const diagram =
    !!option.graphic && (!option.series || (Array.isArray(option.series) && !option.series.length));
  useEffect(() => {
    const node = container.current;
    if (!node) return;
    const chart = echarts.init(node, undefined, {
      renderer: "svg",
      ...(diagram && { width: 720, height: 360 }),
    });
    try {
      chart.setOption({ ...option, animation: false, aria: { enabled: true } });
      if (diagram) {
        chart.getZr().flush();
        const svg = node.querySelector("svg");
        if (svg) {
          const { x, y, width, height } = svg.getBBox();
          svg.setAttribute("viewBox", [x - 8, y - 8, width + 16, height + 16].join(" "));
          svg.removeAttribute("width");
          svg.removeAttribute("height");
        }
      }
    } catch (error) {
      chart.dispose();
      throw error;
    }
    const describe = () => {
      if (diagram) return;
      node.dataset.ocOutline = chartReading(chart.getOption());
    };
    node.addEventListener("openclass-read-view", describe);
    const observer = new ResizeObserver(() => chart.resize());
    if (!diagram) observer.observe(node);
    return () => {
      node.removeEventListener("openclass-read-view", describe);
      observer.disconnect();
      chart.dispose();
    };
  }, [diagram, option]);
  return (
    <div
      ref={container}
      data-oc-readout=""
      role="img"
      aria-label={spec.title}
      className={diagram ? "oc-graphic" : undefined}
      style={{ width: "100%", height: diagram ? "auto" : 340 }}
    />
  );
}
