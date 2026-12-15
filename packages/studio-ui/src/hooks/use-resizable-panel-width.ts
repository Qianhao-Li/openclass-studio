import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

type ResizablePanelWidthOptions = {
  width: number;
  minWidth: number;
  maxWidth: number;
  onChange: (width: number) => void;
  dragDirection?: "grow-left" | "grow-right";
  keyboardStep?: number;
  label: string;
};

export function useResizablePanelWidth({
  width: preferredWidth,
  minWidth,
  maxWidth,
  onChange,
  dragDirection = "grow-right",
  keyboardStep = 24,
  label,
}: ResizablePanelWidthOptions) {
  // Constrain the displayed width without overwriting the preference in a smaller window.
  const clamp = (value: number) => Math.min(maxWidth, Math.max(minWidth, Math.round(value)));
  const width = clamp(preferredWidth);
  const sign = dragDirection === "grow-left" ? -1 : 1;
  const [isResizing, setIsResizing] = useState(false);
  const dragStart = useRef<{ pointerId: number; x: number; width: number } | null>(null);

  function updateWidth(value: number) {
    const next = clamp(value);
    if (next !== width) onChange(next);
  }

  useEffect(() => {
    if (!isResizing) return;
    const previousCursor = document.body.style.cursor;
    const previousUserSelect = document.body.style.userSelect;
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    return () => {
      document.body.style.cursor = previousCursor;
      document.body.style.userSelect = previousUserSelect;
    };
  }, [isResizing]);

  function handlePointerDown(event: PointerEvent<HTMLElement>) {
    if (event.button !== 0 || !event.isPrimary) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    dragStart.current = { pointerId: event.pointerId, x: event.clientX, width };
    setIsResizing(true);
  }

  function handlePointerMove(event: PointerEvent<HTMLElement>) {
    const start = dragStart.current;
    if (start?.pointerId !== event.pointerId) return;
    updateWidth(start.width + sign * (event.clientX - start.x));
  }

  function stopDragging(event: PointerEvent<HTMLElement>) {
    if (dragStart.current?.pointerId !== event.pointerId) return;
    dragStart.current = null;
    setIsResizing(false);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLElement>) {
    const target = {
      ArrowLeft: width - sign * keyboardStep,
      ArrowRight: width + sign * keyboardStep,
      Home: minWidth,
      End: maxWidth,
    }[event.key];
    if (target === undefined) return;
    event.preventDefault();
    updateWidth(target);
  }

  return {
    width,
    isResizing,
    dragHandleProps: {
      role: "separator",
      tabIndex: 0,
      "aria-orientation": "vertical" as const,
      "aria-valuemin": minWidth,
      "aria-valuemax": maxWidth,
      "aria-valuenow": width,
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
