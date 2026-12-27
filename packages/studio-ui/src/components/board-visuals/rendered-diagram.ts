/** Older Mermaid viewers retain graph identifiers in their SVG even when no outline was authored. */
export function renderedFlow(svg: Element): string | undefined {
  const nodes = new Map<string, string>();
  for (const n of svg.querySelectorAll<SVGGElement>("g.node")) {
    const id = n.dataset.id || n.id.split("-flowchart-").at(-1)?.replace(/-\d+$/, ""),
      title = (n.querySelector(".nodeLabel")?.textContent || n.textContent)?.trim();
    if (id && title) nodes.set(id, title);
  }
  if (!nodes.size) return;
  const captions = new Map(
    Array.from(svg.querySelectorAll("g.edgeLabel [data-id]"), (n) => [
      n.getAttribute("data-id"),
      n.textContent?.trim(),
    ]),
  );
  const seen = new Set<string>(),
    lines: string[] = [];
  for (const edge of svg.querySelectorAll("path[data-edge][data-id]")) {
    const id = edge.getAttribute("data-id") || "",
      key = id.replace(/^L_/, "").replace(/_\d+$/, "");
    const pairs = Array.from(nodes.keys()).filter(
      (src) => key.startsWith(src + "_") && nodes.has(key.slice(src.length + 1)),
    );
    if (pairs.length !== 1) return;
    const from = pairs[0],
      to = key.slice(from.length + 1);
    const head = Boolean(edge.getAttribute("marker-end")),
      tail = Boolean(edge.getAttribute("marker-start"));
    const arrow = head && tail ? " ↔ " : head ? " → " : tail ? " ← " : " — ";
    const caption = captions.get(id);
    lines.push(nodes.get(from) + arrow + nodes.get(to) + (caption ? " (" + caption + ")" : ""));
    seen.add(from);
    seen.add(to);
  }
  for (const [id, text] of nodes) if (!seen.has(id)) lines.push(text);
  return lines.join("\n");
}

/** Match retained Markdown hierarchy to labels actually on screen in pre-outline Markmap lessons. */
export function retainedOutline(svg: Element, markdown: string) {
  const groups = Array.from(svg.querySelectorAll("g[data-node-id]"));
  if (!groups.length) return;
  const visible = groups
    .map((g) => (g.textContent || "").replace(/\s+/g, " ").trim())
    .filter(Boolean);
  const normalize = (value: string) =>
    value
      .replace(/!?(?:\[([^\]]+)\])\([^)]*\)/g, "$1")
      .replace(/[\\*`_~]/g, "")
      .replace(/\s+/g, " ")
      .trim();
  let heading = 0;
  const lines: string[] = [];
  for (const raw of markdown.split(/\r?\n/)) {
    const match = /^( *)(#{1,6}|[-+*]|\d+[.)])\s+(.+)$/.exec(raw);
    if (!match) continue;
    const depth =
      match[2][0] === "#"
        ? (heading = match[2].length - 1)
        : heading + 1 + Math.floor(match[1].length / 2);
    const title = normalize(match[3]);
    if (visible.includes(title)) lines.push("  ".repeat(Math.min(depth, 32)) + "• " + title);
  }
  return lines.length ? lines.join("\n") : undefined;
}
