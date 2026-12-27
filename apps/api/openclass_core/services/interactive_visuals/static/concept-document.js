// Local authoring only emits script-free portable teaching documents. The course reader
// supplies the same opaque-frame surface measurement and reading protocol as hosted apps.
(() => {
  const root = document.getElementById("board-component");
  const board = window.__OC_BOARD__;
  if (!root || !board?.channel || typeof board.spec?.payload?.html !== "string") return;
  const frame = document.createElement("iframe");
  frame.title = board.spec.title;
  frame.referrerPolicy = "no-referrer";
  frame.setAttribute("sandbox", "allow-scripts");
  frame.style.cssText = "display:block;width:100%;height:350px;border:none";
  frame.addEventListener("load", () => {
    window.__OC_READY__ = true;
    parent.postMessage({ type: "ready", channel: board.channel }, "*");
  });
  new ResizeObserver(() => parent.postMessage({
    type: "layout", channel: board.channel, height: Math.ceil(root.getBoundingClientRect().height + 8),
  }, "*")).observe(root);
  frame.srcdoc = board.spec.payload.html;
  root.append(frame);
})();
