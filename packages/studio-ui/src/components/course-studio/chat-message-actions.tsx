import { Check, Copy, CopyX, GitFork, LoaderCircle, MoreHorizontal, PencilLine, RefreshCcw, Square, Trash2, Volume2, type LucideIcon } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import clsx from "clsx";

import type { CourseChatMessageView } from "../chatbot";
import { MessageActionButton } from "./message-action-button";
import type { useChatSpeech } from "../../hooks/course-studio/use-chat-speech";
import { writeTextToClipboard } from "../../lib/clipboard";
import styles from "./chat-message-actions.module.css";

export type MessageSpeech = Pick<ReturnType<typeof useChatSpeech>,
  "speechMessageId" | "speechStatus" | "speechStatusText" | "speakMessage" | "stopSpeech">;

export type MessageActionsProps = {
  onStartEdit?: () => void;
  onRegenerate?: () => void;
  onFork?: () => void;
  onDelete?: () => void;
  deleteLabel?: string;
  deleteDisabledReason?: string | null;
  speech?: MessageSpeech;
};

type MenuAction = { label: string; icon: LucideIcon; run: () => void; disabledReason?: string | null; danger?: boolean };

function MessageActionMenu({ items, label }: { items: MenuAction[]; label: string }) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);

  useLayoutEffect(() => {
    const anchor = trigger.current;
    const popup = menu.current;
    if (!open || !anchor || !popup) return;
    // Keep the menu in the conversation even when the last reply sits above the composer.
    const box = anchor.getBoundingClientRect();
    const margin = 4;
    const pane = anchor.closest("[data-chat-scroll-area]")?.getBoundingClientRect();
    const left = Math.max(0, pane?.left ?? 0) + margin;
    const right = Math.min(window.innerWidth, pane?.right ?? window.innerWidth) - margin;
    const top = Math.max(0, pane?.top ?? 0) + margin;
    const bottom = Math.min(window.innerHeight, pane?.bottom ?? window.innerHeight) - margin;
    const below = bottom - box.bottom - margin;
    const above = box.top - top - margin;
    const openAbove = below < popup.scrollHeight && above > below;
    popup.style.maxHeight = `${Math.max(0, openAbove ? above : below)}px`;
    popup.style.left = `${Math.max(left, Math.min(box.left, right - popup.offsetWidth))}px`;
    popup.style.top = `${openAbove ? box.top - popup.offsetHeight - margin : box.bottom + margin}px`;
    (popup.querySelector<HTMLButtonElement>("button:not(:disabled)") ?? popup).focus({ preventScroll: true });

    const dismiss = (event: Event) => {
      if (!(event.target instanceof Node) || !popup.contains(event.target)) popup.hidePopover();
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

  return <>
    <MessageActionButton ref={trigger} iconOnly label={label} popoverTarget={id}
      aria-haspopup="menu" aria-expanded={open} aria-controls={id}
      onKeyDown={(event) => {
        if (event.key === "ArrowDown") {
          event.preventDefault();
          menu.current?.showPopover();
        }
      }}>
      <MoreHorizontal aria-hidden />
    </MessageActionButton>
    <div ref={menu} id={id} popover="auto" role="menu" aria-label={label} tabIndex={-1}
      className={styles.menu} style={{ visibility: open ? undefined : "hidden" }}
      onToggle={(event) => setOpen(event.newState === "open")}
      onBlur={(event) => {
        if (event.relatedTarget && event.relatedTarget !== trigger.current && !event.currentTarget.contains(event.relatedTarget)) {
          event.currentTarget.hidePopover();
        }
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          event.stopPropagation();
          close();
          return;
        }
        if (event.key === "Tab") {
          close();
          return;
        }
        const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("button:not(:disabled)"));
        const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
        let next: number;
        switch (event.key) {
          case "ArrowDown": next = index + 1; break;
          case "ArrowUp": next = index - 1; break;
          case "Home": next = 0; break;
          case "End": next = buttons.length - 1; break;
          default: return;
        }
        event.preventDefault();
        if (buttons.length) buttons[(next + buttons.length) % buttons.length].focus();
      }}>
      {items.map(({ label: itemLabel, icon: Icon, run, disabledReason, danger }) => (
        <button key={itemLabel} type="button" role="menuitem" disabled={!!disabledReason}
          className={clsx(styles.menuItem, danger && styles.danger)}
          onClick={() => { close(); run(); }}>
          <Icon aria-hidden size={15} />
          <span>{itemLabel}{disabledReason && <small>{disabledReason}</small>}</span>
        </button>
      ))}
    </div>
  </>;
}

export function ChatMessageActions({ message, onStartEdit, onRegenerate, onFork, onDelete, deleteLabel,
  deleteDisabledReason, speech }: MessageActionsProps & { message: CourseChatMessageView }) {
  const [copyStatus, setCopyStatus] = useState<"copy" | "copied" | "copyFailed">("copy");
  const resetCopy = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(resetCopy.current), []);

  async function copy() {
    const copied = await writeTextToClipboard(message.content);
    window.clearTimeout(resetCopy.current);
    setCopyStatus(copied ? "copied" : "copyFailed");
    resetCopy.current = window.setTimeout(() => setCopyStatus("copy"), 1600);
  }

  const assistant = message.role === "assistant";
  const readyReply = assistant && message.status !== "pending" && message.status !== "error";
  const playback = speech?.speechMessageId === message.id ? speech.speechStatus : "idle";
  const reading = playback === "loading" || playback === "playing" || playback === "paused";
  const CopyIcon = copyStatus === "copied" ? Check : copyStatus === "copyFailed" ? CopyX : Copy;
  const menu: MenuAction[] = [];
  if (assistant && onRegenerate) menu.push({ label: "Regenerate answer", icon: RefreshCcw, run: onRegenerate });
  if (!assistant && onDelete) menu.push({
    label: deleteLabel ?? "Hide conversation", icon: Trash2, run: onDelete, disabledReason: deleteDisabledReason, danger: true,
  });

  return (
    <div role="group" aria-label={assistant ? "Reply actions" : "Message actions"}
      onMouseUp={(event) => event.stopPropagation()}>
      <div className={clsx(styles.actions, !assistant && styles.alignEnd)}>
        <MessageActionButton label={{ copy: "Copy", copied: "Copied", copyFailed: "Copy failed" }[copyStatus]} onClick={() => void copy()}>
          <CopyIcon aria-hidden />
        </MessageActionButton>
        {readyReply && onFork && (
          <MessageActionButton label="Fork from here" onClick={onFork}>
            <GitFork aria-hidden />
          </MessageActionButton>
        )}
        {readyReply && speech && (
          <MessageActionButton label={reading ? "Stop reading" : "Read aloud"} aria-busy={playback === "loading"}
            data-active={reading || undefined} onClick={() => reading ? speech.stopSpeech() : void speech.speakMessage(message.content, message.id)}>
            {playback === "loading" ? <LoaderCircle aria-hidden className="animate-spin" /> : reading ? <Square aria-hidden /> : <Volume2 aria-hidden />}
          </MessageActionButton>
        )}
        {!assistant && onStartEdit && (
          <MessageActionButton label={"Edit this message"} onClick={onStartEdit}><PencilLine aria-hidden /></MessageActionButton>
        )}
        {menu.length > 0 && <MessageActionMenu label={"More actions"} items={menu} />}
      </div>
      {readyReply && playback === "error" && <p role="status" className="mt-1 px-2 text-xs text-amber-700">{speech?.speechStatusText}</p>}
    </div>
  );
}
