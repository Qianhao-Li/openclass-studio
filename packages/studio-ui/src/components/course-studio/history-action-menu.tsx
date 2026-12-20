"use client";

import { MoreHorizontal } from "lucide-react";
import { useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import styles from "./chat-message-actions.module.css";

export function HistoryActionCount({ count, id }: { count?: number; id?: string }) {
  return count && count > 0
    ? <span id={id} data-history-count="" className="ms-auto min-w-5 rounded-full bg-[var(--surface-muted)] px-1.5 text-center text-xs font-semibold tabular-nums">{count}</span>
    : null;
}

export function HistoryActionMenu({ label, children }: { label: string; children: ReactNode }) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);

  useLayoutEffect(() => {
    const anchor = trigger.current;
    const popup = menu.current;
    if (!open || !anchor || !popup) return;
    // Native popovers escape the History scroll container without moving the rows.
    const position = () => {
      const box = anchor.getBoundingClientRect();
      const gap = 6;
      const below = window.innerHeight - box.bottom - gap * 2;
      const above = box.top - gap * 2;
      const flip = below < popup.scrollHeight && above > below;
      popup.style.maxHeight = Math.max(0, flip ? above : below) + "px";
      popup.style.left = Math.max(gap, Math.min(window.innerWidth - gap, box.right) - popup.offsetWidth) + "px";
      popup.style.top = (flip ? box.top - popup.offsetHeight - gap : box.bottom + gap) + "px";
    };
    position();
    popup.querySelector<HTMLElement>("button:enabled,a")?.focus({ preventScroll: true });

    // A pending editor or chat scroll must not close a keyboard-operated History menu.
    const follow = (event: Event) => {
      if (event.target instanceof Node && event.target.contains(anchor)) position();
    };
    const visibility = new IntersectionObserver(([entry]) => {
      if (entry && !entry.isIntersecting && popup.matches(":popover-open")) popup.hidePopover();
    });
    visibility.observe(anchor);
    window.addEventListener("resize", position);
    window.addEventListener("scroll", follow, true);
    return () => {
      visibility.disconnect();
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", follow, true);
    };
  }, [open]);

  function close() {
    menu.current?.hidePopover();
    trigger.current?.focus({ preventScroll: true });
  }

  return <>
    <button type="button" ref={trigger} data-history-actions="" popoverTarget={id}
      title={label} aria-label={label} aria-controls={id} aria-expanded={open}
      className="inline-flex size-9 shrink-0 items-center justify-center rounded-lg text-gray-500 hover:bg-gray-100 hover:text-black focus-visible:outline-2 focus-visible:outline-blue-500 aria-expanded:bg-gray-100 aria-expanded:text-black pointer-coarse:size-11"
      onClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => {
        if (event.key === "ArrowDown") {
          event.preventDefault();
          menu.current?.showPopover();
        }
      }}>
      <MoreHorizontal size={18} aria-hidden />
    </button>
    <div id={id} ref={menu} popover="auto" role="group" aria-label={label}
      className={styles.menu + " min-w-44 overscroll-contain"} style={{ visibility: open ? undefined : "hidden" }}
      onToggle={(event) => setOpen(event.newState === "open")}
      onClick={(event) => event.stopPropagation()}
      onClickCapture={(event) => {
        const target = (event.target as Element).closest("button:enabled,a");
        // Return focus before launching a dialog. Keep votes visible for immediate feedback.
        if (target && event.currentTarget.contains(target) && !target.hasAttribute("aria-pressed")) close();
      }}
      onKeyDown={(event) => {
        // The information dialog is a React portal and owns its own keyboard events.
        if (!event.currentTarget.contains(event.target as Node)) return;
        if (event.key === "Escape" || event.key === "Tab") {
          if (event.key === "Escape") event.preventDefault();
          event.stopPropagation();
          close();
          return;
        }
        const items = Array.from(event.currentTarget.querySelectorAll<HTMLElement>("button:enabled,a"));
        const current = items.indexOf(document.activeElement as HTMLElement);
        const next = { ArrowDown: current + 1, ArrowUp: current - 1, Home: 0, End: items.length - 1 }[event.key];
        if (next === undefined || !items.length) return;
        event.preventDefault();
        event.stopPropagation();
        items[(next + items.length) % items.length].focus();
      }}>
      {children}
    </div>
  </>;
}
