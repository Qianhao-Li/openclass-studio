import { useCallback, useState, useSyncExternalStore } from "react";
import { useResizablePanelWidth } from "../use-resizable-panel-width";

const CHAT_PANEL_WIDTH_STORAGE_KEY = "openclass:studio:chat-panel-width";
const CHAT_PANEL_DEFAULT_WIDTH = 380;
const CHAT_PANEL_MIN_WIDTH = 300;
const CHAT_PANEL_MAX_WIDTH = 640;
const RIGHT_SIDEBAR_WIDTH_STORAGE_KEY = "openclass:studio:right-sidebar-width";
const RIGHT_SIDEBAR_DEFAULT_WIDTH = 360;
const RIGHT_SIDEBAR_MIN_WIDTH = 280;
const RIGHT_SIDEBAR_MAX_WIDTH = 900;

// Keep phones in reading mode when rotated without changing short desktop windows.
const MOBILE_LAYOUT = "(max-width: 700px), (pointer: coarse) and (max-width: 1024px) and (max-height: 500px)";

function subscribeViewport(listener: () => void) {
  window.addEventListener("resize", listener);
  return () => window.removeEventListener("resize", listener);
}

export function useStudioPanels(lessonId: string | undefined) {
  const mobile = useSyncExternalStore(subscribeViewport, () => window.matchMedia(MOBILE_LAYOUT).matches, () => true);
  // Start each mobile lesson in reading mode. Keep desktop choices across resizes and lesson changes.
  const [desktop, setDesktop] = useState({ topCollapsed: false, chatCollapsed: false });
  const [phone, setPhone] = useState({ lessonId, topCollapsed: true, chatCollapsed: true });
  if (phone.lessonId !== lessonId) setPhone({ lessonId, topCollapsed: true, chatCollapsed: true });
  const { topCollapsed, chatCollapsed } = mobile ? phone : desktop;
  function setTopCollapsed(collapsed: boolean) {
    // On a phone, opening the editor tools must also reveal the board beneath the chat.
    if (mobile) setPhone(current => ({ ...current, topCollapsed: collapsed, chatCollapsed: !collapsed || current.chatCollapsed }));
    else setDesktop(current => ({ ...current, topCollapsed: collapsed }));
  }
  const setChatCollapsed = useCallback((collapsed: boolean) => {
    if (mobile) setPhone(current => ({ ...current, chatCollapsed: collapsed }));
    else setDesktop(current => ({ ...current, chatCollapsed: collapsed }));
  }, [mobile]);
  const {
    width: chatPanelWidth,
    isResizing: isChatPanelResizing,
    dragHandleProps: chatPanelResizeHandleProps,
  } = useResizablePanelWidth({
    storageKey: CHAT_PANEL_WIDTH_STORAGE_KEY,
    defaultWidth: CHAT_PANEL_DEFAULT_WIDTH,
    minWidth: CHAT_PANEL_MIN_WIDTH,
    maxWidth: CHAT_PANEL_MAX_WIDTH,
    label: "Adjust Chatbot width",
  });
  const {
    width: rightSidebarWidth,
    isResizing: isRightSidebarResizing,
    dragHandleProps: rightSidebarResizeHandleProps,
  } = useResizablePanelWidth({
    storageKey: RIGHT_SIDEBAR_WIDTH_STORAGE_KEY,
    defaultWidth: RIGHT_SIDEBAR_DEFAULT_WIDTH,
    minWidth: RIGHT_SIDEBAR_MIN_WIDTH,
    maxWidth: RIGHT_SIDEBAR_MAX_WIDTH,
    dragDirection: "grow-left",
    label: "Adjust course workbench auxiliary width",
  });
  return {
    mobile, topCollapsed, setTopCollapsed, chatCollapsed, setChatCollapsed,
    chatPanelWidth, isChatPanelResizing, chatPanelResizeHandleProps,
    rightSidebarWidth, isRightSidebarResizing, rightSidebarResizeHandleProps,
  };
}
