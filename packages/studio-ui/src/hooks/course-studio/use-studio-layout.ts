import { useEffect, useMemo, useState } from "react";
import { PAGE_ZOOM_DEFAULT, PAGE_ZOOM_MAX, PAGE_ZOOM_MIN } from "../../components/course-studio/page-settings";
import { useResizablePanelWidth } from "../use-resizable-panel-width";

const CHAT_KEY = "openclass:studio:chat-panel-width";
const TOOLS_KEY = "openclass:studio:right-sidebar-width";
const ZOOM_KEY = "openclass:studio:page-zoom";
const LEGACY_CHAT = 380;
const DEFAULT_TOOLS = 360;
const MIN_CHAT = 300;
const MIN_TOOLS = 280;
const MIN_BOARD = 280;

type Layout = { chat: number; tools: number; zoom: number };
export type BoardLayout = {
  automatic: boolean;
  zoom: number;
  setZoom: (value: number) => void;
  reset: () => void;
};

function readManualLayout(): Layout | null {
  if (typeof window === "undefined") return null;
  try {
    const read = (key: string, min: number, max: number) => {
      const value = Number(localStorage.getItem(key));
      return Number.isInteger(value) && value >= min && value <= max ? value : null;
    };
    const chat = read(CHAT_KEY, MIN_CHAT, 640) ?? LEGACY_CHAT;
    const tools = read(TOOLS_KEY, MIN_TOOLS, 900) ?? DEFAULT_TOOLS;
    const zoom = read(ZOOM_KEY, PAGE_ZOOM_MIN, PAGE_ZOOM_MAX);
    // Older clients wrote both defaults on mount. Only an intentional adjustment now saves zoom.
    if (!zoom && chat === LEGACY_CHAT && tools === DEFAULT_TOOLS) return null;
    return { chat, tools, zoom: zoom ?? PAGE_ZOOM_DEFAULT };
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
  // The tools overlay only occupies a grid column at the xl breakpoint.
  const available = width - (sidebarOpen && width >= 1280 ? DEFAULT_TOOLS : 0);
  const autoChat = Math.max(MIN_CHAT, Math.min(480, Math.round(available * 0.32)));
  const defaults = useMemo(() => ({
    chat: autoChat, tools: DEFAULT_TOOLS, zoom: PAGE_ZOOM_DEFAULT,
  }), [autoChat]);
  const current = manual ?? defaults;

  const chat = useResizablePanelWidth({
    width: current.chat,
    minWidth: MIN_CHAT,
    maxWidth: Math.max(MIN_CHAT, Math.min(640, width - MIN_BOARD)),
    onChange: value => setManual({ ...current, chat: value }),
    dragDirection: chatOnRight ? "grow-left" : "grow-right",
    label: chatLabel,
  });
  const sidebar = useResizablePanelWidth({
    width: current.tools,
    minWidth: MIN_TOOLS,
    maxWidth: Math.max(MIN_TOOLS, Math.min(900, width - MIN_BOARD - (chatCollapsed ? 0 : chat.width))),
    onChange: value => setManual({ ...current, tools: value }),
    dragDirection: chatOnRight ? "grow-right" : "grow-left",
    label: sidebarLabel,
  });

  const dragging = chat.isResizing || sidebar.isResizing;
  useEffect(() => {
    if (dragging || !manual) return;
    try {
      localStorage.setItem(CHAT_KEY, String(manual.chat));
      localStorage.setItem(TOOLS_KEY, String(manual.tools));
      localStorage.setItem(ZOOM_KEY, String(manual.zoom));
    } catch { /* Keep the setting for this tab when storage is unavailable. */ }
  }, [dragging, manual]);

  // Moving a divider only needs to resize the grid. Keep the editor and lesson tree
  // out of the drag loop while the mode and zoom stay the same.
  const desktop = desktopWidth !== null;
  const automatic = !manual;
  const zoom = current.zoom;
  const layout = useMemo<BoardLayout | undefined>(() => !desktop ? undefined : ({
    automatic, zoom,
    setZoom: value => {
      if (value !== zoom) setManual(previous => ({ ...(previous ?? defaults), zoom: value }));
    },
    reset: () => {
      setManual(null);
      try {
        for (const key of [CHAT_KEY, TOOLS_KEY, ZOOM_KEY]) localStorage.removeItem(key);
      } catch { /* The in-memory layout still resets. */ }
    },
  }), [automatic, defaults, desktop, zoom]);

  return { chat, sidebar, layout };
}
