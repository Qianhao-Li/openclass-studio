// The figure is a native ProseMirror node view. Keep its controls in the same document.
const glyphs = {
  close: "M6 6l12 12M18 6 6 18",
  edit: "M14 5l5 5M4 20l4.5-1L21 6.5 17.5 3 5 15.5 4 20Z",
  reference: "M3 5h14 M8 12h13 M8 19h13 M3 12v7",
  expand: "M21 21l-5.1-5.1 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0z M7.5 10.5h6 M10.5 7.5v6",
  collapse: "M21 21l-5.1-5.1 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0z M7.5 10.5h6",
  copy: "M10 8h9a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-9a2 2 0 0 1-2-2v-9a2 2 0 0 1 2-2z M5 16a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2",
  copied: "M20 6 9 17l-5-5",
  failed: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0z M12 7v6 M12 16v.1",
};
type FigureGlyph = keyof typeof glyphs;

export function setFigureAction(button: HTMLButtonElement, glyph: FigureGlyph, label: string) {
  button.title = label;
  button.setAttribute("aria-label", label);
  button.querySelector("path")!.setAttribute("d", glyphs[glyph]);
}

export function figureAction(doc: Document, glyph: FigureGlyph, label: string) {
  const button = doc.createElement("button");
  button.type = "button";
  button.className = "oc-figure-action";
  const ns = "http://www.w3.org/2000/svg";
  const svg = doc.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", "18");
  svg.setAttribute("height", "18");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  svg.appendChild(doc.createElementNS(ns, "path"));
  button.appendChild(svg);
  setFigureAction(button, glyph, label);
  return button;
}

export function figureExpansion(dom: HTMLElement, openLabel: string, closeLabel: string) {
  const button = figureAction(dom.ownerDocument, "expand", openLabel);
  button.setAttribute("aria-expanded", "false");
  function setExpanded(expanded: boolean) {
    dom.classList.toggle("is-expanded", expanded);
    if (typeof dom.showPopover === "function") {
      if (expanded) {
        dom.setAttribute("popover", "manual");
        dom.showPopover();
      } else {
        if (dom.matches(":popover-open")) dom.hidePopover();
        dom.removeAttribute("popover");
      }
    }
    button.setAttribute("aria-expanded", String(expanded));
    setFigureAction(button, expanded ? "collapse" : "expand", expanded ? closeLabel : openLabel);
    button.focus({ preventScroll: true });
  }
  button.addEventListener("click", () => setExpanded(!dom.classList.contains("is-expanded")));
  dom.addEventListener("keydown", event => {
    if (event.key === "Escape" && dom.classList.contains("is-expanded")) {
      event.preventDefault();
      setExpanded(false);
    }
  });
  return button;
}
