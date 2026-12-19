import clsx from "clsx";
import { PanelSeparator, useStackedChat } from "./studio-panel-grid";
import { ChevronDown, ChevronLeft, ChevronRight, ChevronUp, MessageSquare } from "lucide-react";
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
  const stacked = useStackedChat();
  const Chevron = stacked ? (collapsed ? ChevronUp : ChevronDown) : collapsed ? ChevronRight : ChevronLeft;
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
      className={clsx(
        "absolute z-40 flex items-center justify-center gap-1 border border-gray-200 bg-white text-gray-500 shadow-sm transition-colors hover:bg-gray-50 hover:text-gray-900 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-gray-500",
        stacked ? [
          "left-2 h-8 w-14",
          collapsed ? "bottom-0 rounded-t-lg border-b-0" : "bottom-[calc(var(--chat-panel-size)-2rem)] rounded-b-lg border-t-0",
        ] : [
          "top-1/2 h-16 w-6 -translate-y-1/2 flex-col",
          "left-0 rounded-r-lg border-l-0",
        ],
      )}
    >
      <MessageSquare className="size-3.5" aria-hidden />
      <Chevron className="size-4" aria-hidden />
    </button>
    <aside
      id={id}
      inert={collapsed}
      onKeyDown={handleEscape}
      className={clsx(
        "flex min-h-0 min-w-0 flex-col border-gray-200 bg-white",
        collapsed ? "invisible absolute" : "relative",
        stacked ? "order-last inset-x-0 bottom-0 h-[var(--chat-panel-size)] border-t pt-8" : [
          "h-full",
          collapsed && "inset-y-0 w-[var(--chat-panel-size)]",
          "left-0 border-r",
        ],
      )}
    >
      <PanelSeparator panel="chat" />
      {children}
    </aside>
  </>;
}
