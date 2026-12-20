import { useCallback, useEffect, useMemo, useState } from "react";
import { useResizablePanelSize } from "../use-resizable-panel-size";

const RATIO_KEY = "openclass:studio:chat-panel-ratio";
const PHONE_KEY = "openclass:studio:mobile-chat-ratios";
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

function readPhoneRatios() {
  const defaults = { height: 0.46, width: 0.42 };
  try {
    const saved = JSON.parse(localStorage.getItem(PHONE_KEY) ?? "null");
    for (const key of ["height", "width"] as const) {
      const ratio = saved?.[key];
      if (typeof ratio === "number" && ratio > 0 && ratio < 1) defaults[key] = ratio;
    }
  } catch { /* Invalid or unavailable local preferences. */ }
  return defaults;
}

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
  width, mobile, stackedHeight, chatOnRight, chatCollapsed, sidebarOpen, chatLabel, sidebarLabel,
}: {
  width: number;
  mobile: boolean;
  stackedHeight: number | null;
  chatOnRight: boolean;
  chatCollapsed: boolean;
  sidebarOpen: boolean;
  chatLabel: string;
  sidebarLabel: string;
}) {
  const [manual, setManual] = useState(readManualLayout);
  const [phone, setPhone] = useState(readPhoneRatios);
  const stacked = stackedHeight !== null;
  const current = manual ?? defaults;
  const sidebar = useResizablePanelSize({
    size: current.tools,
    minSize: MIN_TOOLS,
    maxSize: Math.max(MIN_TOOLS, Math.min(900, width - MIN_BOARD - (chatCollapsed ? 0 : MIN_CHAT))),
    onChange: tools => setManual(previous => ({ ...(previous ?? defaults), tools })),
    dragDirection: chatOnRight ? "grow-right" : "grow-left",
    label: sidebarLabel,
  });

  // Below xl the tools overlay the board. Only an inline tools column consumes split space.
  const available = stackedHeight ?? (width - (sidebarOpen && width >= 1280 ? sidebar.size : 0));
  // Short viewports (including an open keyboard) still need room for both reading areas.
  const minChat = stacked ? Math.min(292, Math.floor(available * 0.62)) : MIN_CHAT;
  const minBoard = stacked ? Math.min(168, Math.floor(available * 0.32)) : MIN_BOARD;
  const maxChat = Math.max(minChat, available - minBoard);
  if (manual?.legacyWidth && !mobile && width && !chatCollapsed) {
    setManual({ ...manual, ratio: Math.min(manual.legacyWidth, maxChat) / available, legacyWidth: undefined });
  }

  const dimension = stacked ? "height" : "width";
  const chat = useResizablePanelSize({
    size: (mobile ? phone[dimension] : current.ratio) * available,
    minSize: minChat,
    maxSize: maxChat,
    onChange: size => {
      if (available <= 0) return;
      const ratio = size / available;
      if (mobile) setPhone(previous => ({ ...previous, [dimension]: ratio }));
      else setManual(previous => ({ ...(previous ?? defaults), ratio }));
    },
    dragDirection: stacked ? "grow-up" : chatOnRight ? "grow-left" : "grow-right",
    label: chatLabel,
  });

  useEffect(() => {
    if (!mobile || chat.isResizing) return;
    try {
      localStorage.setItem(PHONE_KEY, JSON.stringify(phone));
    } catch { /* Keep using this tab's split when storage is disabled. */ }
  }, [mobile, chat.isResizing, phone]);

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
  const desktop = !mobile;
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
