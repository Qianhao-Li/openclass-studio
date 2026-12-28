// Measure in the SVG's own coordinate system. Only display attributes change,
// never the stored construction or the coordinates of its points.
function fitLabels(svg: SVGSVGElement) {
  const scale = svg.getScreenCTM()?.a;
  if (!scale || scale <= 0) return;
  const texts = Array.from(svg.querySelectorAll<SVGTextElement>("text[font-size]"));
  if (!texts.length || texts.length > 128) return;
  const bounds = svg.viewBox.baseVal;
  for (const text of texts) {
    text.style.removeProperty("font-size");
    text.removeAttribute("dx");
    if (text.parentElement?.querySelector(":scope > circle")) continue;
    const original = Number(text.getAttribute("font-size"));
    const size = Math.min(original * 1.65, 11.5 / scale);
    if (original > 0 && size > original) text.style.fontSize = size + "px";
  }
  const boxes = texts.map(t => t.getBBox());
  const paths = Array.from(svg.querySelectorAll<SVGGeometryElement>("path,line"))
    .filter(p => !p.closest("g[transform]"));
  const moves = texts.map((text, i) => {
    if (text.closest("g[transform]")) return 0;
    const { x, y, width, height } = boxes[i];
    const shift = Math.max(1 - x, Math.min(0, bounds.width - x - width - 1));
    if (paths.length * texts.length > 1200 || !/^\p{L}[′'₀-₉0-9]?$/u.test(text.textContent ?? "")) return shift;
    // Keep short vertex labels near their anchors. Shift sideways only if a
    // stroke crosses the glyph and the new location is clear of other labels.
    function crossed(dx: number) {
      for (const sx of [0.5, 0.25, 0.75, 0.08, 0.92])
        for (const sy of [0.5, 0.25, 0.75]) {
          const pt = new DOMPoint(x + width * sx + dx, y + height * sy);
          if (paths.some(p => p.isPointInStroke(pt))) return true;
        }
      return false;
    }
    if (crossed(shift)) {
      for (const dx of [-width / 2, width / 2, -width, width]) {
        if (x + dx < 1 || x + width + dx > bounds.width - 1 || crossed(dx)) continue;
        if (!boxes.some((b, j) => j !== i && b.x < x + dx + width && b.x + b.width > x + dx
          && b.y < y + height && b.y + b.height > y)) return dx;
      }
    }
    return shift;
  });
  moves.forEach((dx, i) => { if (dx) texts[i].setAttribute("dx", String(dx)); });
}

export function watchPlane(svg: SVGSVGElement) {
  const fit = () => fitLabels(svg);
  const resize = new ResizeObserver(fit);
  const layers = new MutationObserver(fit);
  resize.observe(svg);
  layers.observe(svg, { childList: true, subtree: true });
  return () => { resize.disconnect(); layers.disconnect(); };
}
