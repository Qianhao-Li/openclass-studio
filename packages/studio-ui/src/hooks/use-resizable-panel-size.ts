import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

type ResizablePanelSizeOptions = {
  size: number;
  minSize: number;
  maxSize: number;
  onChange: (size: number) => void;
  dragDirection?: "grow-left" | "grow-right" | "grow-up";
  keyboardStep?: number;
  label: string;
};

export function useResizablePanelSize({
  size: preferredSize,
  minSize,
  maxSize,
  onChange,
  dragDirection = "grow-right",
  keyboardStep = 24,
  label,
}: ResizablePanelSizeOptions) {
  // Constrain the displayed size without overwriting the preference in a smaller window.
  const clamp = (value: number) => Math.min(maxSize, Math.max(minSize, Math.round(value)));
  const size = clamp(preferredSize);
  const stacked = dragDirection === "grow-up";
  const sign = dragDirection === "grow-right" ? 1 : -1;
  const coordinate = stacked ? "clientY" : "clientX";
  const [isResizing, setIsResizing] = useState(false);
  const dragStart = useRef<{ pointerId: number; position: number; size: number; axis: typeof coordinate } | null>(null);

  function updateSize(value: number) {
    const next = clamp(value);
    if (next !== size) onChange(next);
  }

  useEffect(() => {
    if (!isResizing) return;
    const previousCursor = document.body.style.cursor;
    const previousUserSelect = document.body.style.userSelect;
    document.body.style.cursor = stacked ? "row-resize" : "col-resize";
    document.body.style.userSelect = "none";
    return () => {
      document.body.style.cursor = previousCursor;
      document.body.style.userSelect = previousUserSelect;
    };
  }, [isResizing, stacked]);

  function handlePointerDown(event: PointerEvent<HTMLElement>) {
    if (event.button !== 0 || !event.isPrimary) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    dragStart.current = { pointerId: event.pointerId, position: event[coordinate], size, axis: coordinate };
    setIsResizing(true);
  }

  function handlePointerMove(event: PointerEvent<HTMLElement>) {
    const start = dragStart.current;
    if (start?.pointerId !== event.pointerId || start.axis !== coordinate) return;
    updateSize(start.size + sign * (event[coordinate] - start.position));
  }

  function stopDragging(event: PointerEvent<HTMLElement>) {
    if (dragStart.current?.pointerId !== event.pointerId) return;
    dragStart.current = null;
    setIsResizing(false);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLElement>) {
    const target = {
      [stacked ? "ArrowUp" : "ArrowLeft"]: size - sign * keyboardStep,
      [stacked ? "ArrowDown" : "ArrowRight"]: size + sign * keyboardStep,
      Home: minSize,
      End: maxSize,
    }[event.key];
    if (target === undefined) return;
    event.preventDefault();
    updateSize(target);
  }

  return {
    size,
    isResizing,
    dragHandleProps: {
      role: "separator",
      tabIndex: 0,
      "aria-orientation": stacked ? "horizontal" as const : "vertical" as const,
      "aria-valuemin": minSize,
      "aria-valuemax": maxSize,
      "aria-valuenow": size,
      "aria-label": label,
      title: label,
      style: { touchAction: "none" },
      onPointerDown: handlePointerDown,
      onPointerMove: handlePointerMove,
      onPointerUp: stopDragging,
      onPointerCancel: stopDragging,
      onLostPointerCapture: stopDragging,
      onKeyDown: handleKeyDown,
    },
  };
}
