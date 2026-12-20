import { useInterfaceLanguage } from "../../contexts/interface-language-context";
import { useSidebarOpen, type StudioSidebar } from "../../hooks/course-studio/use-studio-sidebar";
import clsx from "clsx";
import { createContext, useContext, useLayoutEffect, useRef, useState, useSyncExternalStore, type CSSProperties, type ReactNode } from "react";

import { useStudioLayout, type BoardLayout } from "../../hooks/course-studio/use-studio-layout";

export const HistoryVisibleContext = createContext(true);
const BoardLayoutContext = createContext<BoardLayout | undefined>(undefined);
const PanelContext = createContext<(ReturnType<typeof useStudioLayout> & { chatOnRight: boolean; stacked: boolean; mobile: boolean }) | null>(null);

export const useBoardLayout = () => useContext(BoardLayoutContext);

export const useStackedChat = () => useContext(PanelContext)?.stacked;

function subscribeViewport(listener: () => void) {
  window.addEventListener("resize", listener);
  return () => window.removeEventListener("resize", listener);
}

// Keep the lesson tree as stable children. During a drag only the grid and its handles need new dimensions.
export function StudioPanelGrid({ mobile, chatOnRight = false, chatCollapsed, sidebar, children }: {
  mobile: boolean;
  chatOnRight?: boolean;
  chatCollapsed: boolean;
  sidebar: StudioSidebar;
  children: ReactNode;
}) {
  const sidebarOpen = useSidebarOpen(sidebar);
  const { texts } = useInterfaceLanguage();
  const width = useSyncExternalStore(subscribeViewport, () => window.innerWidth, () => 0);
  const portrait = useSyncExternalStore(subscribeViewport, () => window.innerHeight >= window.innerWidth, () => true);
  const stacked = mobile && (portrait || width < 600);
  const grid = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState(0);
  useLayoutEffect(() => {
    const element = grid.current;
    if (!stacked || !element) return;
    // Banners and the toolbar can change the available space without resizing the window.
    const measure = () => setHeight(element.clientHeight);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [stacked]);
  const panels = useStudioLayout({
    width, mobile, stackedHeight: stacked ? height : null, chatOnRight, chatCollapsed, sidebarOpen,
    chatLabel: stacked ? texts.studio.adjustChatbotHeight : texts.studio.adjustChatbotWidth,
    sidebarLabel: "Adjust course workbench auxiliary width",
  });
  const inlineChat = !stacked && !chatCollapsed;

  return (
    <PanelContext.Provider value={{ ...panels, chatOnRight, stacked, mobile }}>
      <BoardLayoutContext.Provider value={panels.layout}>
        <div
          ref={grid}
          style={{
            "--chat-panel-size": `min(${panels.chat.size}px, 100%)`,
            "--sidebar-width": `${panels.sidebar.size}px`,
            "--board-outline-right": chatOnRight && chatCollapsed ? "28px" : undefined,
          } as CSSProperties}
          className={clsx(
            "relative grid min-h-0 flex-1 overflow-hidden [reading-flow:grid-rows]",
            stacked && !chatCollapsed ? "grid-rows-[minmax(0,1fr)_var(--chat-panel-size)]" : "grid-rows-1",
            !inlineChat ? "grid-cols-[minmax(0,1fr)]" : chatOnRight
              ? "grid-cols-[minmax(0,1fr)_var(--chat-panel-size)]"
              : "grid-cols-[var(--chat-panel-size)_minmax(0,1fr)]",
            sidebarOpen && !inlineChat && (chatOnRight
              ? "xl:grid-cols-[var(--sidebar-width)_minmax(0,1fr)]"
              : "xl:grid-cols-[minmax(0,1fr)_var(--sidebar-width)]"),
            sidebarOpen && inlineChat && (chatOnRight
              ? "xl:grid-cols-[var(--sidebar-width)_minmax(0,1fr)_var(--chat-panel-size)]"
              : "xl:grid-cols-[var(--chat-panel-size)_minmax(0,1fr)_var(--sidebar-width)]"),
          )}
        >
          <HistoryVisibility sidebar={sidebar}>{children}</HistoryVisibility>
        </div>
      </BoardLayoutContext.Provider>
    </PanelContext.Provider>
  );
}

function HistoryVisibility({ sidebar, children }: { sidebar: StudioSidebar; children: ReactNode }) {
  const visible = useSyncExternalStore(sidebar.subscribe, sidebar.historyVisible, sidebar.historyVisible);
  return <HistoryVisibleContext.Provider value={visible}>{children}</HistoryVisibleContext.Provider>;
}

export function PanelSeparator({ panel }: { panel: "chat" | "sidebar" }) {
  const panels = useContext(PanelContext);
  if (!panels) return null;
  const { dragHandleProps, isResizing } = panels[panel];
  const horizontal = panel === "chat" && panels.stacked;
  const touch = panel === "chat" && panels.mobile;
  const right = panel === "chat" ? panels.chatOnRight : !panels.chatOnRight;
  return (
    <div
      {...dragHandleProps}
      className={clsx(
        "group absolute z-30 items-center justify-center outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-gray-500",
        panel === "chat" ? "flex" : "hidden xl:flex",
        horizontal ? "inset-x-0 top-0 h-8 cursor-row-resize" : [
          "inset-y-0 cursor-col-resize",
          touch ? ["w-6", right ? "-left-3" : "-right-3"] : ["w-3", right ? "-left-1.5" : "-right-1.5"],
        ],
        isResizing && "bg-gray-100/60",
      )}
    >
      <span className={clsx(
        "rounded-full transition-colors group-hover:bg-gray-500 group-focus-visible:bg-gray-500",
        horizontal ? "h-1 w-14" : "h-14 w-1",
        touch || isResizing ? "bg-gray-400" : "bg-transparent",
      )} />
    </div>
  );
}
