import { createRoot } from "react-dom/client";
import type { ComponentType } from "react";
import type { VisualProps } from "./types";

type FigureWindow = Window & {
  __OC_BOARD__?: VisualProps & { channel: string };
  __OC_READY__?: boolean;
};

export function start(Figure: ComponentType<VisualProps>) {
  const frame = window as FigureWindow;
  const data = frame.__OC_BOARD__;
  const container = document.getElementById("board-component");
  if (!data || !container) return;
  container.style.font = "15px/1.5 system-ui, sans-serif";
  const send = (type: string, fields = {}) =>
    parent.postMessage({ type, channel: data.channel, ...fields }, "*");
  window.addEventListener("error", (event) => send("error", { message: event.message }));
  new ResizeObserver(() =>
    send("layout", { height: Math.max(52, Math.ceil(container.getBoundingClientRect().height + 12)) }),
  ).observe(container);
  const observer = new MutationObserver(() => {
    if (container.querySelector("[role=alert]")) {
      send("error", { message: container.textContent });
      observer.disconnect();
    } else if (container.querySelector(".oc-composition, svg :is(path,rect,line,text,polygon), .oc-calculator input[type=range], form .oc-choice input[type=radio]")) {
      frame.__OC_READY__ = true;
      send("ready");
      observer.disconnect();
    }
  });
  observer.observe(container, { childList: true, subtree: true });
  createRoot(container).render(<Figure spec={data.spec} />);
}
