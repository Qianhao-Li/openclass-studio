import { useCallback, useEffect, useMemo, useState } from "react";
import { useResizablePanelWidth } from "../use-resizable-panel-width";

const RATIO_KEY = "openclass:studio:chat-panel-ratio";
const TOOLS_KEY = "openclass:studio:right-sidebar-width";
const OLD_CHAT_KEY = "openclass:studio:chat-panel-width";
const OLD_ZOOM_KEY = "openclass:studio:page-zoom";
const DEFAULT_RATIO = 0.32;
const DEFAULT_TOOLS = 360;
const MIN_CHAT = 300;
const MIN_TOOLS = 280;
const MIN_BOARD = 280;

type Layout = { ratio: number; tools: number; legacyWidth?: number; soloScale?: number };
export type BoardLayout = {
  automatic: boolean;
  minWidth: number;
  maxWidth: number;
  scale: number;
  resizeBoard: (width: number, inset: number) => void;
  reset: () => void;
};

function readManualLayout(): Layout | null {
  if (typeof window === "undefined") return null;
  try {
    const ratio = Number(localStorage.getItem(RATIO_KEY));
    const savedTools = Number(localStorage.getItem(TOOLS_KEY));
    const tools = savedTools >= MIN_TOOLS && savedTools <= 900 ? savedTools : DEFAULT_TOOLS;
    if (ratio > 0 && ratio < 1) return { ratio, tools };
    // Convert old pixel preferences once, when a desktop split is actually visible.
    // Old clients stored 380/360 even on first load. Never restore their fixed zoom.
    const chat = Number(localStorage.getItem(OLD_CHAT_KEY));
    const legacyWidth = chat >= MIN_CHAT && chat <= 640 ? chat : undefined;
    if ((!legacyWidth || legacyWidth === 380) && tools === DEFAULT_TOOLS && !localStorage.getItem(OLD_ZOOM_KEY)) return null;
    return { ratio: DEFAULT_RATIO, tools, legacyWidth };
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
  const defaults = { ratio: DEFAULT_RATIO, tools: DEFAULT_TOOLS };
  const current = manual ?? defaults;
  const sidebar = useResizablePanelWidth({
    width: current.tools,
    minWidth: MIN_TOOLS,
    maxWidth: Math.max(MIN_TOOLS, Math.min(900, width - MIN_BOARD - (chatCollapsed ? 0 : MIN_CHAT))),
    onChange: tools => setManual({ ...current, tools, soloScale: undefined }),
    dragDirection: chatOnRight ? "grow-right" : "grow-left",
    label: sidebarLabel,
  });

  // Below xl the tools overlay the board. Only an inline tools column consumes split space.
  const available = width - (sidebarOpen && width >= 1280 ? sidebar.width : 0);
  const maxChat = Math.max(MIN_CHAT, available - MIN_BOARD);
  if (manual?.legacyWidth && desktopWidth && !chatCollapsed) {
    setManual({ ratio: Math.min(manual.legacyWidth, maxChat) / available, tools: manual.tools });
  }

  const setRatio = useCallback((chatWidth: number) => {
    if (!available) return;
    const ratio = Math.min(maxChat, Math.max(MIN_CHAT, Math.round(chatWidth))) / available;
    setManual(previous => ({ ratio, tools: previous?.tools ?? DEFAULT_TOOLS }));
  }, [available, maxChat]);

  const chat = useResizablePanelWidth({
    width: current.ratio * available,
    minWidth: MIN_CHAT,
    maxWidth: maxChat,
    onChange: setRatio,
    dragDirection: chatOnRight ? "grow-left" : "grow-right",
    label: chatLabel,
  });

  const dragging = chat.isResizing || sidebar.isResizing;
  useEffect(() => {
    if (dragging || !manual || manual.legacyWidth) return;
    try {
      localStorage.setItem(RATIO_KEY, String(manual.ratio));
      localStorage.setItem(TOOLS_KEY, String(manual.tools));
      localStorage.removeItem(OLD_CHAT_KEY);
      localStorage.removeItem(OLD_ZOOM_KEY);
    } catch { /* Keep the split in this tab if storage is unavailable. */ }
  }, [dragging, manual]);

  const automatic = !manual;
  const desktop = desktopWidth !== null;
  const scale = chatCollapsed ? manual?.soloScale ?? 1 : 1;
  const layout = useMemo<BoardLayout | undefined>(() => !desktop ? undefined : ({
    automatic,
    minWidth: MIN_BOARD,
    maxWidth: available - (chatCollapsed ? 0 : MIN_CHAT),
    scale,
    resizeBoard: (target, inset) => {
      if (!chatCollapsed) return setRatio(available - target);
      // With chat hidden the reader can zoom out without reopening it.
      const soloScale = (Math.min(available, Math.max(MIN_BOARD, target)) - inset) / (available - inset);
      setManual(previous => ({ ratio: previous?.ratio ?? DEFAULT_RATIO, tools: previous?.tools ?? DEFAULT_TOOLS, soloScale }));
    },
    reset: () => {
      setManual(null);
      try {
        for (const key of [RATIO_KEY, TOOLS_KEY, OLD_CHAT_KEY, OLD_ZOOM_KEY]) localStorage.removeItem(key);
      } catch { /* The in-memory layout still resets. */ }
    },
  }), [automatic, available, chatCollapsed, desktop, scale, setRatio]);

  return { chat, sidebar, layout };
}
