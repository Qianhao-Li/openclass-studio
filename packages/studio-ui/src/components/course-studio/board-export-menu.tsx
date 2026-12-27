"use client";

import { ChevronDown, Download, type LucideIcon } from "lucide-react";
import { useId, useLayoutEffect, useRef, useState } from "react";
import styles from "./board-export-menu.module.css";

type ExportOption = {
  name: string;
  label: string;
  title?: string;
  icon: LucideIcon;
  separate?: boolean;
  run: () => void;
};

export function BoardExportMenu({ label, options, disabled, className }: {
  label: string;
  options: ExportOption[];
  disabled?: boolean;
  className?: string;
}) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);

  useLayoutEffect(() => {
    const button = trigger.current;
    const popup = menu.current;
    if (!open || !button || !popup) return;
    // The toolbar scrolls on narrow screens. Position in the viewport's top layer.
    const rect = button.getBoundingClientRect();
    const gap = 6;
    const below = window.innerHeight - rect.bottom - gap * 2;
    const above = rect.top - gap * 2;
    const flip = below < popup.scrollHeight && above > below;
    popup.style.maxHeight = Math.max(0, flip ? above : below) + "px";
    popup.style.left = Math.max(gap, Math.min(rect.right, window.innerWidth - gap) - popup.offsetWidth) + "px";
    popup.style.top = (flip ? rect.top - popup.offsetHeight - gap : rect.bottom + gap) + "px";
    popup.querySelector("button")?.focus({ preventScroll: true });
    const dismiss = (event: Event) => {
      if (!(event.target instanceof Node && popup.contains(event.target))) popup.hidePopover();
    };
    window.addEventListener("resize", dismiss);
    window.addEventListener("scroll", dismiss, true);
    return () => {
      window.removeEventListener("resize", dismiss);
      window.removeEventListener("scroll", dismiss, true);
    };
  }, [open]);

  function close() {
    menu.current?.hidePopover();
    trigger.current?.focus({ preventScroll: true });
  }

  return (
    <>
      <button ref={trigger} type="button" data-course-export="" className={className}
        popoverTarget={id} aria-haspopup="menu" aria-expanded={open} aria-controls={id}
        disabled={disabled} onKeyDown={event => {
          if (event.key === "ArrowDown") {
            event.preventDefault();
            menu.current?.showPopover();
          }
        }}>
        <Download size={16} aria-hidden />{label}<ChevronDown size={13} aria-hidden />
      </button>
      <div ref={menu} id={id} popover="auto" role="menu" aria-label={label} data-course-export=""
        className={styles.menu} style={{ visibility: open ? undefined : "hidden" }}
        onToggle={event => setOpen(event.newState === "open")}
        onKeyDown={event => {
          if (event.key === "Tab" || event.key === "Escape") {
            if (event.key === "Escape") event.preventDefault();
            event.stopPropagation();
            close();
            return;
          }
          const entries = Array.from(event.currentTarget.querySelectorAll("button"));
          const index = entries.indexOf(document.activeElement as HTMLButtonElement);
          const next = { ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: entries.length - 1 }[event.key];
          if (next === undefined) return;
          event.preventDefault();
          event.stopPropagation();
          entries[(next + entries.length) % entries.length].focus();
        }}>
        {options.map(({ name, label: itemLabel, title, icon: Icon, separate, run }) => (
          <button key={name} type="button" role="menuitem" tabIndex={-1}
            aria-label={itemLabel} title={title} data-separate={separate || undefined}
            onClick={() => { close(); run(); }}>
            <Icon size={16} aria-hidden />{name}
          </button>
        ))}
      </div>
    </>
  );
}
