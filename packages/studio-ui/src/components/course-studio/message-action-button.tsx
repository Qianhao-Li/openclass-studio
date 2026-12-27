import clsx from "clsx";
import type { ComponentPropsWithRef } from "react";
import styles from "./chat-message-actions.module.css";

export function MessageActionButton({ label, iconOnly, title, children, className, ...props }:
  ComponentPropsWithRef<"button"> & { label: string; iconOnly?: boolean }) {
  return (
    <button {...props} type="button" aria-label={label} title={title ?? label}
      className={clsx(styles.action, iconOnly && styles.iconOnly, className)}>
      {children}
      {!iconOnly && <span className={styles.caption} aria-hidden="true">{label}</span>}
    </button>
  );
}
