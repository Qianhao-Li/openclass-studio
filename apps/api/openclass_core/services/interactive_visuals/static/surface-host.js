(() => {
  const root = document.getElementById("board-component");
  const board = window.__OC_BOARD__;
  const helper = window.__OC_SURFACE_SOURCE__;
  if (!root || !board?.channel || typeof helper !== "string") return;

  const frames = new Map();
  const instrumented = new WeakMap();
  const reported = new WeakSet();
  let space = { expanded: false, fit: "width", height: Math.max(470, Math.min(950, screen.availHeight * 0.78)) };

  function sendSpace(frame) {
    frame.contentWindow?.postMessage({ type: "openclass-board-surface-space", ...space }, "*");
  }

  function announce(element, fluid) {
    if (reported.has(element)) return;
    reported.add(element);
    parent.postMessage({ type: "board_surface", channel: board.channel, fluid }, "*");
  }

  function sizeNativeSurface() {
    // Older retained target-game runtimes expose the same timer and playfield, without the new attribute.
    const isTargetGame = board.spec.engine === "activity" && board.spec.payload?.kind === "target-game";
    const legacy = isTargetGame && root.querySelector('[role="timer"]')?.parentElement?.nextElementSibling;
    const field = root.querySelector("[data-oc-playfield]") || (legacy?.querySelector?.("button") ? legacy : null);
    if (!field || field.closest('[data-oc-sizing="fixed"]')) return;
    const width = field.getBoundingClientRect().width;
    if (width <= 0) return;
    const surrounding = Math.max(0, root.getBoundingClientRect().height - field.getBoundingClientRect().height);
    const height = space.expanded ? Math.max(160, space.height - surrounding) : Math.max(240, Math.min(680, width * 0.65));
    const cssHeight = Math.round(height) + "px";
    if (field.style.height !== cssHeight) field.style.height = cssHeight;
    announce(field, true);
  }

  function attach(frame) {
    if (!(frame instanceof HTMLIFrameElement) || !frame.sandbox.contains("allow-scripts") || frame.sandbox.contains("allow-same-origin")) return;
    const source = frame.getAttribute("srcdoc");
    if (!source || instrumented.get(frame) === source) return;
    if (source.includes('data-oc-surface-measurer="1"')) return;

    // Install once when a retained document mounts. Later viewport messages resize the same running app.
    const script = '<script data-oc-surface-measurer="1">' + helper.replace(/<\/script/gi, "<\\/script") + "<" + "/script>";
    // A retained program can itself contain complete HTML document strings. The HTML
    // parser attaches a trailing script to the body without changing those bytes.
    const enhanced = source + "\n" + script;
    instrumented.set(frame, enhanced);
    if (frame.contentWindow) frames.set(frame.contentWindow, frame);
    frame.addEventListener("load", () => {
      if (!frame.contentWindow) return;
      frames.set(frame.contentWindow, frame);
      sendSpace(frame);
    }, { once: true });
    frame.srcdoc = enhanced;
  }

  function scan(element) {
    if (!(element instanceof Element)) return;
    if (element.matches("iframe[srcdoc]")) attach(element);
    for (const frame of element.querySelectorAll("iframe[srcdoc]")) attach(frame);
  }

  new MutationObserver(records => {
    for (const record of records) {
      if (record.type === "attributes") attach(record.target);
      else for (const element of record.addedNodes) scan(element);
    }
    for (const [win, frame] of frames) if (!frame.isConnected) frames.delete(win);
    sizeNativeSurface();
  }).observe(root, { subtree: true, childList: true, attributes: true, attributeFilter: ["srcdoc"] });

  addEventListener("message", event => {
    const message = event.data;
    if (event.source === parent && message?.type === "board_viewport" && message.channel === board.channel && Number.isFinite(message.height)) {
      space = { expanded: message.expanded === true, fit: message.fit === "viewport" ? "viewport" : "width", height: Math.max(200, Math.min(1600, message.height)) };
      for (const frame of frames.values()) sendSpace(frame);
      sizeNativeSurface();
      return;
    }
    const frame = frames.get(event.source);
    if (!frame?.isConnected || event.origin !== "null" || message?.type !== "openclass-board-surface-size" || !Number.isFinite(message.height)) return;
    const height = Math.max(100, Math.min(1800, Math.round(message.height))) + "px";
    if (frame.style.height !== height) frame.style.height = height;
    announce(frame, message.fluid === true);
  });
  if (board.spec.engine === "activity") new ResizeObserver(sizeNativeSurface).observe(root);
  scan(root);
  sizeNativeSurface();
})();
