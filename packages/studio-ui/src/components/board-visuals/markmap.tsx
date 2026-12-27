"use client";

import { useEffect, useRef } from "react";
import { parse } from "@markmap/parse";
import { Markmap } from "@markmap/view";
import type { VisualProps } from "./types";

type Inline = { type: string; value?: string; alt?: string | null; children?: Inline[] };
function label(parts: Inline[]): string {
  return parts
    .map((part) => part.value ?? part.alt ?? (part.children ? label(part.children) : ""))
    .join("");
}

export default function KnowledgeMap({ spec }: VisualProps) {
  const container = useRef<SVGSVGElement>(null);
  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const { root } = parse(String(spec.payload));
    const map = Markmap.create(element, root);
    const describe = () => {
      const lines: string[] = [];
      function visit(node: typeof root, depth: number) {
        const folded = map.foldedIds.has(node.id);
        const title = label(node.content);
        if (title) lines.push("  ".repeat(depth) + "• " + title + (folded ? " […]" : ""));
        if (!folded) node.children.forEach((child) => visit(child, depth + (title ? 1 : 0)));
      }
      visit(root, 0);
      element.dataset.ocOutline = lines.join("\n");
    };
    describe();
    const off = map.on("fold", describe);
    return () => {
      off();
      map.destroy();
    };
  }, [spec]);
  return <svg ref={container} aria-label={spec.title} style={{ width: "100%", height: 380 }} />;
}
