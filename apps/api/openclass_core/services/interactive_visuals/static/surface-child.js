(() => {
  if (window.parent === window) return;
  const clamp = (n, min, max) => Math.max(min, Math.min(max, n));
  const pixels = text => Number.parseFloat(text) || 0;
  let field, ratio, fluid, lastHeight = 0, scheduled = false;
  let space = { expanded: false, fit: "width", height: 720 };

  function discover() {
    const body = document.body;
    const canvases = [...body.querySelectorAll("canvas")].filter(canvas => {
      const box = canvas.getBoundingClientRect();
      return box.width >= 120 && box.height >= 80;
    });
    const explicit = body.querySelector("[data-oc-playfield]");
    const control = body.querySelector("button,input,[role=button],canvas[tabindex]");
    field = explicit || (canvases.length === 1 && control ? canvases[0] : null);
    if (!field || field.closest('[data-oc-sizing="fixed"]')) return;
    const box = field.getBoundingClientRect();
    ratio = field instanceof HTMLCanvasElement && field.width && field.height ? field.width / field.height : box.width / box.height;
    const style = getComputedStyle(field);
    fluid = !!field.closest('[data-oc-sizing="fluid"]') || (style.maxWidth === "none" && box.width >= body.clientWidth * 0.87 &&
      /grid|flex/.test(getComputedStyle(body).display) && (field.style.height.includes("%") || Math.abs(document.documentElement.scrollHeight - innerHeight) < 3));
    observer.observe(field);
  }

  function contentBottom() {
    let bottom = 0;
    for (const item of document.body.children) {
      const box = item.getBoundingClientRect();
      if (box.width || box.height) bottom = Math.max(bottom, box.bottom + scrollY);
    }
    return bottom;
  }

  function fitFixed(width, bodyStyle) {
    const bottomPadding = pixels(bodyStyle.paddingBottom) + pixels(bodyStyle.marginBottom);
    const remaining = Math.max(0, contentBottom() + bottomPadding - field.getBoundingClientRect().height);
    let available = width;
    if (space.expanded && space.fit === "viewport") available = Math.min(available, Math.max(140, space.height - remaining) * ratio);
    const container = field.parentElement;
    if (container && container !== document.body && container.children.length === 1) {
      container.style.maxWidth = "100%";
      container.style.width = "100%";
    }
    const w = Math.max(1, Math.round(Math.min(available, container?.clientWidth || available)));
    field.style.boxSizing = "border-box";
    field.style.maxWidth = "100%";
    field.style.width = w + "px";
    field.style.height = Math.max(1, Math.round(w / ratio)) + "px";

    for (const item of document.body.children) {
      if (item === field || (!item.querySelector("button,input,output") && item.children.length < 2)) continue;
      const max = getComputedStyle(item).maxWidth;
      if (max.endsWith("px") && pixels(max) > 0 && pixels(max) < width) item.style.maxWidth = "100%";
    }
    return contentBottom() + bottomPadding;
  }

  function measure() {
    scheduled = false;
    if (!document.body) return;
    if (!field?.isConnected) discover();
    if (!field || field.closest('[data-oc-sizing="fixed"]') || !Number.isFinite(ratio) || ratio <= 0) return;
    const style = getComputedStyle(document.body);
    const width = document.body.clientWidth - pixels(style.paddingLeft) - pixels(style.paddingRight);
    if (width <= 0) return;
    const desired = fluid
      ? (space.expanded ? space.height : clamp(width * 0.8 + 105, 345, Math.min(960, Math.max(420, space.height))))
      : fitFixed(width, style);
    const height = clamp(Math.ceil(desired), 100, 1800);
    if (lastHeight === height) return;
    lastHeight = height;
    parent.postMessage({ type: "openclass-board-surface-size", height, fluid }, "*");
  }

  function schedule() {
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(measure);
  }
  const observer = new ResizeObserver(schedule);
  function start() {
    observer.observe(document.body);
    new MutationObserver(schedule).observe(document.body, { childList: true, subtree: true });
    schedule();
  }
  addEventListener("message", event => {
    const message = event.data;
    if (event.source !== parent || message?.type !== "openclass-board-surface-space" || !Number.isFinite(message.height)) return;
    space = { expanded: message.expanded === true, fit: message.fit === "viewport" ? "viewport" : "width", height: clamp(message.height, 200, 1600) };
    schedule();
  });
  addEventListener("resize", schedule);
  if (document.body) start();
  else addEventListener("DOMContentLoaded", start, { once: true });
})();
