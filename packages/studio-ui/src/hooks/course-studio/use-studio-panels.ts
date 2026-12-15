import { useCallback, useState, useSyncExternalStore } from "react";
import { useStudioLayout } from "./use-studio-layout";
// Keep phones in reading mode when rotated without changing short desktop windows.
const MOBILE_LAYOUT = "(max-width: 700px), (pointer: coarse) and (max-width: 1024px) and (max-height: 500px)";

function subscribeViewport(listener: () => void) {
  window.addEventListener("resize", listener);
  return () => window.removeEventListener("resize", listener);
}

export function useStudioPanels(lessonId: string | undefined, sidebarOpen: boolean) {
  const desktopWidth = useSyncExternalStore(
    subscribeViewport, () => window.matchMedia(MOBILE_LAYOUT).matches ? null : window.innerWidth, () => null,
  );
  const mobile = desktopWidth === null;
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
  const { chat, sidebar, layout } = useStudioLayout({
    desktopWidth, chatOnRight: false, chatCollapsed, sidebarOpen,
    chatLabel: "Adjust Chatbot width",
    sidebarLabel: "Adjust course workbench auxiliary width",
  });
  return {
    mobile, topCollapsed, setTopCollapsed, chatCollapsed, setChatCollapsed, layout,
    chatPanelWidth: chat.width, isChatPanelResizing: chat.isResizing, chatPanelResizeHandleProps: chat.dragHandleProps,
    rightSidebarWidth: sidebar.width, isRightSidebarResizing: sidebar.isResizing, rightSidebarResizeHandleProps: sidebar.dragHandleProps,
  };
}
