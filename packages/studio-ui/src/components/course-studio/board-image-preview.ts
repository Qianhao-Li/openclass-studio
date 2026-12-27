import { figureAction } from "./figure-actions";

// The modal lives outside the editable document. Reuse the already authorized
// image URL and keep selection, document serialization and URL ownership intact.
export function enableBoardImagePreview(image: HTMLImageElement, details?: HTMLElement[]) {
  const doc = image.ownerDocument;
  const expand = "Expand";
  let dialog: HTMLDialogElement | undefined;
  image.tabIndex = 0;
  image.setAttribute("role", "button");
  image.setAttribute("aria-haspopup", "dialog");
  image.setAttribute("aria-label", [expand, image.alt].filter(Boolean).join(" · "));

  function open() {
    if (dialog?.open || !image.naturalWidth || !image.currentSrc) return;
    const modal = doc.createElement("dialog");
    dialog = modal;
    modal.className = "oc-board-image-preview";
    modal.setAttribute("aria-label", image.alt || expand);
    const close = figureAction(doc, "close", "Close");
    const large = doc.createElement("img");
    large.alt = image.alt;
    large.referrerPolicy = "no-referrer";
    large.src = image.currentSrc;
    const caption = doc.createElement("div");
    if (details) {
      for (const detail of details) caption.appendChild(detail.cloneNode(true));
    } else {
      caption.textContent = image.title || image.alt;
    }
    modal.append(close, large, caption);
    modal.addEventListener("click", (event) => {
      if (event.target === modal || event.target === large || close.contains(event.target as Node)) modal.close();
    });
    modal.addEventListener("close", () => {
      modal.remove();
      if (dialog === modal) dialog = undefined;
    }, { once: true });
    doc.body.appendChild(modal);
    modal.showModal();
  }
  function click(event: MouseEvent) {
    if (event.button === 0 && !event.shiftKey && !event.metaKey && !event.ctrlKey && !event.altKey) open();
  }
  function keydown(event: KeyboardEvent) {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    event.stopPropagation();
    open();
  }
  image.addEventListener("click", click);
  image.addEventListener("keydown", keydown);
  return () => {
    image.removeEventListener("click", click);
    image.removeEventListener("keydown", keydown);
    dialog?.close();
    dialog?.remove();
  };
}
