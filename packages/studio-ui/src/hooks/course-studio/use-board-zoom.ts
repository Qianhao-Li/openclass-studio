import { useCallback, useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import {
  normalizePageZoom, PAGE_ZOOM_DEFAULT, PAGE_ZOOM_MIN, PAGE_ZOOM_MAX, PAGE_ZOOM_WHEEL_SENSITIVITY,
} from "../../components/course-studio/page-settings";
import type { BoardLayout } from "./use-studio-layout";

const percent = (width: number, paper: number) => Math.round(1000 * width / paper) / 10;

export function useBoardZoom(
  scrollRef: RefObject<HTMLDivElement | null>,
  paperWidth: number,
  layout?: BoardLayout,
) {
  const [localZoom, setLocalZoom] = useState(PAGE_ZOOM_DEFAULT);
  const [space, setSpace] = useState({ width: 0, inset: 0 });
  const previous = useRef<number | null>(null);
  const pointer = useRef<number | null>(null);
  const scale = layout?.scale;

  useLayoutEffect(() => {
    const scroll = scrollRef.current;
    const frame = scroll?.firstElementChild;
    const paper = frame?.firstElementChild;
    if (!scroll || !(frame instanceof HTMLElement) || !(paper instanceof HTMLElement) || scale === undefined) {
      previous.current = null;
      return;
    }

    // Transforms leave layout dimensions unchanged. Size the scroll track to the
    // painted sheet, including after fonts, images or the editor change its height.
    const style = getComputedStyle(frame);
    const gutters = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
    const fit = () => {
      const width = scroll.clientWidth - gutters;
      if (width <= 0) return;
      const pixels = Math.floor(width * scale * 100) / 100;
      const next = pixels / paperWidth;
      const prior = previous.current;
      const height = Math.ceil(paper.offsetHeight * next);
      const top = scroll.scrollTop;
      const anchor = pointer.current ?? 0;
      pointer.current = null;
      previous.current = next;
      scroll.style.setProperty("--board-fit-pixels", String(pixels));
      scroll.style.setProperty("--board-fit-height", `${height}px`);
      if (prior && prior !== next && (top || anchor)) {
        scroll.scrollTop = (top + anchor) * next / prior - anchor;
      }
      const inset = scroll.offsetWidth - width;
      setSpace(last => last.width === pixels && last.inset === inset ? last : { width: pixels, inset });
    };
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(scroll);
    observer.observe(paper, { box: "border-box" });
    return () => {
      observer.disconnect();
      scroll.style.removeProperty("--board-fit-pixels");
      scroll.style.removeProperty("--board-fit-height");
    };
  }, [scrollRef, paperWidth, scale]);

  const zoom = layout && space.width ? percent(space.width, paperWidth) : localZoom;
  const min = layout ? percent(layout.minWidth - space.inset, paperWidth) : PAGE_ZOOM_MIN;
  const max = layout ? percent(layout.maxWidth - space.inset, paperWidth) : PAGE_ZOOM_MAX;

  const change = useCallback((value: number) => {
    if (!layout) return setLocalZoom(normalizePageZoom(value));
    // Zoom and the divider are two controls for the same split. The next measured
    // width, including any change in scrollbar visibility, is the source of truth.
    const target = Math.max(min, Math.min(max, value));
    if (target === zoom) return;
    layout.resizeBoard(Math.round(target * paperWidth / 100) + space.inset, space.inset);
  }, [layout, min, max, paperWidth, space.inset, zoom]);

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
      if (layout) {
        pointer.current = y;
        change(next);
        return;
      }
      const x = event.clientX - bounds.left;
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
