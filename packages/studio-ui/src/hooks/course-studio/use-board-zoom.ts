import { useCallback, useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import {
  normalizePageZoom, PAGE_ZOOM_DEFAULT, PAGE_ZOOM_MIN, PAGE_ZOOM_MAX, PAGE_ZOOM_WHEEL_SENSITIVITY,
} from "../../components/course-studio/page-settings";
import type { BoardLayout } from "./use-studio-layout";

export function useBoardZoom(
  scrollRef: RefObject<HTMLDivElement | null>,
  paperWidth: number,
  layout?: BoardLayout,
) {
  const [localZoom, setLocalZoom] = useState(PAGE_ZOOM_DEFAULT);
  const [fitZoom, setFitZoom] = useState(PAGE_ZOOM_DEFAULT);
  const previous = useRef<number | null>(null);
  const pointer = useRef<{ x: number; y: number } | null>(null);

  useLayoutEffect(() => {
    const scroll = scrollRef.current;
    const frame = scroll?.firstElementChild;
    const paper = frame?.firstElementChild;
    if (!scroll || !(frame instanceof HTMLElement) || !(paper instanceof HTMLElement) || !layout) {
      scroll?.style.removeProperty("--board-fit-pixels");
      scroll?.style.removeProperty("--board-fit-height");
      previous.current = null;
      return;
    }

    // The first divider movement must freeze the last painted scale, before the
    // new panel width is measured. Older ratio-only preferences fit once on load.
    const fixed = layout.automatic ? null : layout.zoom ?? previous.current;
    const style = getComputedStyle(frame);
    const gutters = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
    const fit = () => {
      const width = scroll.clientWidth - gutters;
      if (width <= 0) return;
      const next = fixed ?? width * 100 / paperWidth;
      const pixels = paperWidth * next / 100;
      const prior = previous.current;
      const height = Math.ceil(paper.offsetHeight * next / 100);
      const top = scroll.scrollTop;
      const offset = scroll.scrollLeft;
      const anchor = pointer.current;
      pointer.current = null;
      previous.current = next;
      scroll.style.setProperty("--board-fit-pixels", String(pixels));
      scroll.style.setProperty("--board-fit-height", `${height}px`);
      if (prior && prior !== next) {
        const y = anchor?.y ?? 0;
        scroll.scrollTop = (top + y) * next / prior - y;
        if (anchor) {
          const left = (zoom: number) => Math.max(gutters / 2, (scroll.clientWidth - paperWidth * zoom / 100) / 2);
          scroll.scrollLeft = (offset + anchor.x - left(prior)) * next / prior + left(next) - anchor.x;
        }
      }
      if (layout.automatic) setFitZoom(next);
      else if (layout.zoom === undefined) layout.setZoom(next);
    };
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(scroll);
    observer.observe(paper, { box: "border-box" });
    // Keep the painted dimensions until the next measurement. Clearing them
    // here collapses the scroll track and loses the reader's position on toggle.
    return () => observer.disconnect();
  }, [scrollRef, paperWidth, layout]);

  const zoom = layout ? Math.round((layout.zoom ?? fitZoom) * 10) / 10 : localZoom;
  const min = Math.min(PAGE_ZOOM_MIN, zoom);
  const max = Math.max(PAGE_ZOOM_MAX, zoom);

  const change = useCallback((value: number) => {
    if (!layout) return setLocalZoom(normalizePageZoom(value));
    const target = Math.max(min, Math.min(max, value));
    if (target !== zoom) layout.setZoom(target);
  }, [layout, min, max, zoom]);

  const fitToWidth = useCallback(() => {
    const width = scrollRef.current?.clientWidth ?? 0;
    const gutters = width >= 768 ? 96 : 48;
    change(width ? (width - gutters) / paperWidth * 100 : PAGE_ZOOM_DEFAULT);
  }, [change, paperWidth, scrollRef]);

  useEffect(() => {
    const scroll = scrollRef.current;
    if (!scroll) return;
    const wheel = (event: WheelEvent) => {
      if (!event.ctrlKey) return;
      event.preventDefault();
      const raw = zoom - event.deltaY * PAGE_ZOOM_WHEEL_SENSITIVITY;
      const next = layout ? Math.min(max, Math.max(min, raw)) : normalizePageZoom(raw);
      if (zoom === next) return;
      const bounds = scroll.getBoundingClientRect();
      const y = event.clientY - bounds.top;
      const x = event.clientX - bounds.left;
      if (layout) {
        pointer.current = { x, y };
        change(next);
        return;
      }
      const left = (scroll.scrollLeft + x) * next / zoom - x;
      const top = (scroll.scrollTop + y) * next / zoom - y;
      change(next);
      requestAnimationFrame(() => { scroll.scrollLeft = left; scroll.scrollTop = top; });
    };
    scroll.addEventListener("wheel", wheel, { capture: true, passive: false });
    return () => scroll.removeEventListener("wheel", wheel, { capture: true });
  }, [change, layout, max, min, scrollRef, zoom]);

  return { zoom, min, max, change, fitToWidth };
}
