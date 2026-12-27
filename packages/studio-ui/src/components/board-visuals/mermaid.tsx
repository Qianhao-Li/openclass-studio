"use client";

import mermaid from "mermaid";
import { useEffect, useRef, useState } from "react";
import type { VisualProps } from "./types";

mermaid.initialize({
  startOnLoad: false,
  securityLevel: "strict",
  maxTextSize: 50_000,
  theme: "base",
  themeVariables: {
    primaryColor: "#e3effc",
    primaryTextColor: "#17497d",
    primaryBorderColor: "#95adc2",
    lineColor: "#718398",
  },
  flowchart: {
    htmlLabels: false,
    useMaxWidth: true,
    wrappingWidth: 210,
    nodeSpacing: 32,
    rankSpacing: 40,
  },
});

type FlowGraph = {
  getVertices(): Map<string, { text?: string }>;
  getEdges(): { start: string; end: string; type?: string; text?: string; stroke?: string }[];
  getSubGraphs(): { title?: string; nodes?: string[]; id: string }[];
};

function plain(value: string) {
  return value
    .replace(/#(\d+);/g, (entity, n) => {
      const code = Number(n);
      return code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : entity;
    })
    .replace(/<br\s*\/?>/gi, " ")
    .replace(/<\/?(?:b|i|em|strong)>/gi, "")
    .trim();
}

// Use Mermaid's own graph database so chained edges, quoted labels and subgraphs agree with the drawing.
async function flowOutline(source: string) {
  const { db } = await mermaid.mermaidAPI.getDiagramFromText(source);
  if (!("getVertices" in db) || !("getEdges" in db)) return "";
  const graph = db as FlowGraph,
    nodes = graph.getVertices();
  const label = (id: string) => plain(nodes.get(id)?.text || id);
  const lines = graph
    .getSubGraphs()
    .map((g) =>
      [plain(String(g.title || g.id)), (g.nodes ?? []).map(label).join("、")].join(" · "),
    );
  const connected = new Set<string>();
  for (const edge of graph.getEdges()) {
    if (edge.stroke === "invisible") continue;
    connected.add(edge.start);
    connected.add(edge.end);
    const arrow = edge.type?.startsWith("double_")
      ? " ↔ "
      : edge.type === "arrow_open"
        ? " — "
        : " → ";
    lines.push(
      label(edge.start) +
        arrow +
        label(edge.end) +
        (edge.text ? " (" + plain(edge.text) + ")" : ""),
    );
  }
  for (const id of nodes.keys()) if (!connected.has(id)) lines.push(label(id));
  return lines.join("\n");
}

export default function Diagram({ spec }: VisualProps) {
  const container = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<Error | null>(null);
  useEffect(() => {
    let mounted = true;
    const source = String(spec.payload);
    void mermaid
      .render("diagram-" + crypto.randomUUID(), source)
      .then(async ({ svg, bindFunctions }) => {
        if (!mounted || !container.current) return;
        const root = container.current;
        root.innerHTML = svg;
        bindFunctions?.(root);
        const drawing = root.querySelector("svg");
        if (/^\s*(?:flowchart|graph)\s/m.test(source)) {
          const outline = await flowOutline(source);
          if (!mounted || !drawing) return;
          root.dataset.ocOutline = outline;
          const description = document.createElementNS("http://www.w3.org/2000/svg", "desc");
          description.textContent = outline;
          drawing.prepend(description);
          // A wide flowchart can scroll horizontally on a phone without shrinking every label.
          const width = drawing.viewBox.baseVal.width;
          if (width > 0)
            drawing.style.minWidth =
              "min(" + Math.ceil(width) + "px, max(100%, " + Math.ceil(width * 0.8) + "px))";
        }
      })
      .catch((e) => {
        if (mounted) setError(e instanceof Error ? e : new Error("Invalid diagram"));
      });
    return () => {
      mounted = false;
    };
  }, [spec]);
  if (error) throw error;
  return (
    <div ref={container} aria-label={spec.title} style={{ overflowX: "auto", maxWidth: "100%" }} />
  );
}
