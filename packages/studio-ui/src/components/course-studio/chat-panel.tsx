import clsx from "clsx";
import { PanelSeparator } from "./studio-panel-grid";
import { ChevronLeft, ChevronRight, MessageSquare } from "lucide-react";
import { useInterfaceLanguage } from "../../contexts/interface-language-context";
import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";

export type ChatPanelProps = {
  mobile: boolean;
  collapsed: boolean;
  onCollapsedChange: (collapsed: boolean) => void;
};

export function ChatPanel({ mobile, collapsed, onCollapsedChange, children }:
  ChatPanelProps & { children: ReactNode }) {
  const { texts } = useInterfaceLanguage();
  const id = useId();
  const toggle = useRef<HTMLButtonElement>(null);
  const Chevron = collapsed ? ChevronRight : ChevronLeft;
  const label = collapsed ? texts.studio.expandChat : texts.studio.collapseChat;

  function handleEscape(event: KeyboardEvent<HTMLElement>) {
    if (!mobile || collapsed || event.key !== "Escape" || event.defaultPrevented) return;
    // Let nested menus handle Escape first. Closed reply popovers stay in the DOM.
    if (event.currentTarget.querySelector('[role="menu"]:not([popover]), [role="dialog"], [aria-haspopup][aria-expanded="true"]')) return;
    onCollapsedChange(true);
    toggle.current?.focus({ preventScroll: true });
  }

  return <>
    <button
      ref={toggle}
      type="button"
      aria-controls={id}
      aria-expanded={!collapsed}
      aria-label={label}
      title={label}
      onClick={() => onCollapsedChange(!collapsed)}
      onKeyDown={handleEscape}
      className="absolute left-0 top-1/2 z-40 flex h-16 w-6 -translate-y-1/2 flex-col items-center justify-center gap-1 rounded-r-lg border border-l-0 border-gray-200 bg-white text-gray-500 shadow-sm transition-colors hover:bg-gray-50 hover:text-gray-900 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-gray-500"
    >
      <MessageSquare className="size-3.5" aria-hidden />
      <Chevron className="size-4" aria-hidden />
    </button>
    <aside
      id={id}
      inert={collapsed}
      onKeyDown={handleEscape}
      className={clsx(
        "flex h-full min-h-0 min-w-0 flex-col border-gray-200 bg-white",
        mobile ? "absolute inset-0 z-20" : [
          collapsed ? "absolute inset-y-0 w-[var(--chat-panel-width)]" : "relative",
          "left-0 border-r",
        ],
        collapsed && "invisible",
      )}
    >
      {!mobile && <PanelSeparator panel="chat" />}
      {children}
    </aside>
  </>;
}
