import clsx from "clsx";
import { createContext, useContext, useSyncExternalStore, type CSSProperties, type ReactNode } from "react";

import { useStudioLayout, type BoardLayout } from "../../hooks/course-studio/use-studio-layout";

export const HistoryVisibleContext = createContext(true);
const BoardLayoutContext = createContext<BoardLayout | undefined>(undefined);
const PanelContext = createContext<(ReturnType<typeof useStudioLayout> & { chatOnRight: boolean }) | null>(null);

export const useBoardLayout = () => useContext(BoardLayoutContext);

function subscribeWidth(listener: () => void) {
  window.addEventListener("resize", listener);
  return () => window.removeEventListener("resize", listener);
}

// Keep the lesson tree as stable children. During a drag only the grid and its handles need new widths.
export function StudioPanelGrid({ mobile, chatOnRight = false, chatCollapsed, sidebarOpen, historyVisible, children }: {
  mobile: boolean;
  chatOnRight?: boolean;
  chatCollapsed: boolean;
  sidebarOpen: boolean;
  historyVisible: boolean;
  children: ReactNode;
}) {
  const width = useSyncExternalStore(subscribeWidth, () => window.innerWidth, () => 0);
  const panels = useStudioLayout({
    desktopWidth: mobile ? null : width, chatOnRight, chatCollapsed, sidebarOpen,
    chatLabel: "Adjust Chatbot width",
    sidebarLabel: "Adjust course workbench auxiliary width",
  });
  const inlineChat = !mobile && !chatCollapsed;

  return (
    <PanelContext.Provider value={{ ...panels, chatOnRight }}>
      <BoardLayoutContext.Provider value={panels.layout}>
        <div
          style={{
            "--chat-panel-width": `min(${panels.chat.width}px, 100%)`,
            "--sidebar-width": `${panels.sidebar.width}px`,
            "--board-outline-right": chatOnRight && chatCollapsed ? "28px" : undefined,
          } as CSSProperties}
          className={clsx(
            "relative grid min-h-0 flex-1 overflow-hidden [reading-flow:grid-rows]",
            !inlineChat ? "grid-cols-[minmax(0,1fr)]" : chatOnRight
              ? "grid-cols-[minmax(0,1fr)_var(--chat-panel-width)]"
              : "grid-cols-[var(--chat-panel-width)_minmax(0,1fr)]",
            sidebarOpen && !inlineChat && (chatOnRight
              ? "xl:grid-cols-[var(--sidebar-width)_minmax(0,1fr)]"
              : "xl:grid-cols-[minmax(0,1fr)_var(--sidebar-width)]"),
            sidebarOpen && inlineChat && (chatOnRight
              ? "xl:grid-cols-[var(--sidebar-width)_minmax(0,1fr)_var(--chat-panel-width)]"
              : "xl:grid-cols-[var(--chat-panel-width)_minmax(0,1fr)_var(--sidebar-width)]"),
          )}
        >
          <HistoryVisibleContext.Provider value={historyVisible}>{children}</HistoryVisibleContext.Provider>
        </div>
      </BoardLayoutContext.Provider>
    </PanelContext.Provider>
  );
}

export function PanelSeparator({ panel }: { panel: "chat" | "sidebar" }) {
  const panels = useContext(PanelContext);
  if (!panels) return null;
  const { dragHandleProps, isResizing } = panels[panel];
  const right = panel === "chat" ? panels.chatOnRight : !panels.chatOnRight;
  return (
    <div
      {...dragHandleProps}
      className={clsx(
        "group absolute inset-y-0 z-30 w-3 cursor-col-resize items-center justify-center outline-none",
        panel === "chat" ? "flex" : "hidden xl:flex",
        right ? "-left-1.5" : "-right-1.5",
        isResizing && "bg-gray-100/60",
      )}
    >
      <span className={clsx(
        "h-14 w-1 rounded-full bg-gray-200 opacity-0 transition group-hover:opacity-100 group-focus-visible:opacity-100",
        isResizing && "bg-gray-400 opacity-100",
      )} />
    </div>
  );
}
