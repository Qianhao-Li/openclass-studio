// Use wheel distance so high-resolution trackpads can make fine adjustments.
(() => {
  const mount = document.getElementById("oc-function-plot");
  const board = Object.values(window.JXG?.boards || {}).find(item => item.containerObj === mount);
  if (!board || !board.attr.zoom.wheel) return;
  const zoom = board.attr.zoom;
  zoom.wheel = false;
  let delta = 0, frame = 0, anchor;
  mount.addEventListener("wheel", event => {
    if (!zoom.enabled || !event.deltaY || !Number.isFinite(event.deltaY)) return;
    event.preventDefault();
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? mount.clientHeight : 1;
    delta += event.deltaY * unit;
    anchor = new JXG.Coords(JXG.COORDS_BY_SCREEN, board.getMousePosition(event), board).usrCoords;
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      const factor = Math.pow(1.04, -Math.max(-120, Math.min(120, delta)) / 100);
      delta = 0;
      const {factorx, factory} = zoom;
      try {
        zoom.factorx = zoom.factory = factor;
        board.zoomIn(anchor[1], anchor[2]);
      } finally {
        zoom.factorx = factorx;
        zoom.factory = factory;
      }
    });
  }, {passive: false});
})();
