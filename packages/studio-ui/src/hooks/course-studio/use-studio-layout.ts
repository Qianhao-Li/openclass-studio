import { useCallback, useEffect, useMemo, useState } from "react";
import { useResizablePanelWidth } from "../use-resizable-panel-width";

const RATIO_KEY = "openclass:studio:chat-panel-ratio";
const TOOLS_KEY = "openclass:studio:right-sidebar-width";
const OLD_CHAT_KEY = "openclass:studio:chat-panel-width";
const ZOOM_KEY = "openclass:studio:page-zoom";
const DEFAULT_RATIO = 0.32;
const DEFAULT_TOOLS = 360;
const MIN_CHAT = 300;
const MIN_TOOLS = 280;
const MIN_BOARD = 280;

type Layout = { ratio: number; tools: number; legacyWidth?: number; zoom?: number };
const defaults: Layout = { ratio: DEFAULT_RATIO, tools: DEFAULT_TOOLS };
export type BoardLayout = {
  automatic: boolean;
  zoom?: number;
  setZoom: (zoom: number) => void;
  toggleAutomatic: () => void;
};

function readManualLayout(): Layout | null {
  if (typeof window === "undefined") return null;
  try {
    const ratio = Number(localStorage.getItem(RATIO_KEY));
    const savedTools = Number(localStorage.getItem(TOOLS_KEY));
    const tools = savedTools >= MIN_TOOLS && savedTools <= 900 ? savedTools : DEFAULT_TOOLS;
    const savedZoom = Number(localStorage.getItem(ZOOM_KEY));
    // Auto fit can fall outside the normal slider range on very small or large screens.
    const zoom = savedZoom >= 1 && savedZoom <= 1000 ? savedZoom : undefined;
    if (ratio > 0 && ratio < 1) return { ratio, tools, zoom };
    // Convert old pixel preferences once, when a desktop split is actually visible.
    const chat = Number(localStorage.getItem(OLD_CHAT_KEY));
    const legacyWidth = chat >= MIN_CHAT && chat <= 640 ? chat : undefined;
    if ((!legacyWidth || legacyWidth === 380) && tools === DEFAULT_TOOLS && !zoom) return null;
    return { ratio: DEFAULT_RATIO, tools, legacyWidth, zoom };
  } catch {
    return null;
  }
}

export function useStudioLayout({
  desktopWidth, chatOnRight, chatCollapsed, sidebarOpen, chatLabel, sidebarLabel,
}: {
  desktopWidth: number | null;
  chatOnRight: boolean;
  chatCollapsed: boolean;
  sidebarOpen: boolean;
  chatLabel: string;
  sidebarLabel: string;
}) {
  const [manual, setManual] = useState(readManualLayout);
  const width = desktopWidth ?? 0;
  const current = manual ?? defaults;
  const sidebar = useResizablePanelWidth({
    width: current.tools,
    minWidth: MIN_TOOLS,
    maxWidth: Math.max(MIN_TOOLS, Math.min(900, width - MIN_BOARD - (chatCollapsed ? 0 : MIN_CHAT))),
    onChange: tools => setManual(previous => ({ ...(previous ?? defaults), tools })),
    dragDirection: chatOnRight ? "grow-right" : "grow-left",
    label: sidebarLabel,
  });

  // Below xl the tools overlay the board. Only an inline tools column consumes split space.
  const available = width - (sidebarOpen && width >= 1280 ? sidebar.width : 0);
  const maxChat = Math.max(MIN_CHAT, available - MIN_BOARD);
  if (manual?.legacyWidth && desktopWidth && !chatCollapsed) {
    setManual({ ...manual, ratio: Math.min(manual.legacyWidth, maxChat) / available, legacyWidth: undefined });
  }

  const chat = useResizablePanelWidth({
    width: current.ratio * available,
    minWidth: MIN_CHAT,
    maxWidth: maxChat,
    onChange: chatWidth => {
      if (available > 0) setManual(previous => ({ ...(previous ?? defaults), ratio: chatWidth / available }));
    },
    dragDirection: chatOnRight ? "grow-left" : "grow-right",
    label: chatLabel,
  });

  const dragging = chat.isResizing || sidebar.isResizing;
  useEffect(() => {
    if (dragging || !manual) return;
    try {
      if (manual.zoom !== undefined) localStorage.setItem(ZOOM_KEY, String(manual.zoom));
      if (manual.legacyWidth) return;
      localStorage.setItem(RATIO_KEY, String(manual.ratio));
      localStorage.setItem(TOOLS_KEY, String(manual.tools));
      localStorage.removeItem(OLD_CHAT_KEY);
    } catch { /* Keep the layout in this tab if storage is unavailable. */ }
  }, [dragging, manual]);

  const automatic = !manual;
  const desktop = desktopWidth !== null;
  const setZoom = useCallback((zoom: number) => {
    setManual(previous => ({ ...(previous ?? defaults), zoom }));
  }, []);
  const layout = useMemo<BoardLayout | undefined>(() => !desktop ? undefined : ({
    automatic, zoom: current.zoom, setZoom,
    toggleAutomatic: () => {
      if (automatic) return setManual(defaults);
      setManual(null);
      try {
        for (const key of [RATIO_KEY, TOOLS_KEY, OLD_CHAT_KEY, ZOOM_KEY]) localStorage.removeItem(key);
      } catch { /* The in-memory layout still resets. */ }
    },
  }), [automatic, current.zoom, desktop, setZoom]);

  return { chat, sidebar, layout };
}
