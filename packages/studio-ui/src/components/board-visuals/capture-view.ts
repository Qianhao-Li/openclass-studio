import { createContext, destroyContext, domToPng } from "modern-screenshot";
import {
  maxImage,
  maxText,
  readableView,
  requestFrameView,
  type ReadingSnapshot,
} from "./reading-snapshot";

/** Freeze the same DOM for the graphic and its readings. Never fetch extra material on export. */
export async function captureView(root: HTMLElement, image: boolean): Promise<ReadingSnapshot> {
  const mediaTasks: Promise<void>[] = [];
  if (image) {
    for (const el of root.querySelectorAll("[data-oc-readout]"))
      el.dispatchEvent(new CustomEvent("openclass-freeze-media", { detail: mediaTasks }));
    if (mediaTasks.length)
      await Promise.race([
        Promise.allSettled(mediaTasks),
        new Promise((done) => setTimeout(done, 600)),
      ]);
  }
  const view = readableView(root);
  const initialText = view.text;
  const frames = Array.from(root.querySelectorAll("iframe")).filter(
    (f) => f.clientWidth && f.clientHeight,
  );
  const children = await Promise.all(
    frames.map((f) =>
      requestFrameView(f, "", image).catch(
        () => ({ text: "", incomplete: true }) as ReadingSnapshot,
      ),
    ),
  );
  const text = [view.text, ...children.map((v) => v.text)].filter(Boolean).join("\n");
  view.text = text.length > maxText ? text.slice(0, maxText - 2) + "\n…" : text;
  if (text.length > maxText || children.some((v) => v.incomplete)) view.incomplete = true;
  if (!image) return view;
  if (children.some((v) => !v.png)) return { ...view, incomplete: true };
  const diagram = root.querySelector<SVGSVGElement>(
    "div[data-oc-outline] > svg[aria-roledescription^=flowchart]",
  );
  const source = diagram || root;
  const width = Math.ceil(
    diagram?.viewBox.baseVal.width || Math.max(root.offsetWidth, root.scrollWidth),
  );
  const height = Math.ceil(
    diagram?.viewBox.baseVal.height || Math.max(root.offsetHeight, root.scrollHeight),
  );
  if (!width || !height || width * height > 16_000_000 || Math.max(width, height) > 16000)
    return { ...view, incomplete: true };
  try {
    const context = await createContext(source, {
      width,
      height,
      scale: Math.min(2, 4096 / Math.max(width, height)),
      font: false,
      timeout: 4000,
      backgroundColor: getComputedStyle(root).colorScheme === "dark" ? "#171717" : "#ffffff",
      fetchFn: async (url) => {
        if (/^(data:|blob:)/i.test(url)) return false;
        throw Error("Image is not embedded in this course");
      },
      filter: (node) =>
        !(
          node instanceof Element &&
          node.matches("script,template,style,input[type=password],input[type=file]")
        ) &&
        (!(node instanceof HTMLIFrameElement) || !!(node.clientWidth && node.clientHeight)),

      onCloneNode: (clone) => {
        if (!(clone instanceof Element)) return;
        const copies = Array.from(clone.querySelectorAll("iframe"));
        copies.forEach((el, index) => {
          const img = document.createElement("img");
          img.style.cssText = el.style.cssText;
          const src = children[index]?.png;
          if (src) img.src = src;
          el.replaceWith(img);
        });
      },
    });
    // Opaque course frames cannot inspect a second document for default styles.
    // An unattached frame makes the renderer inline the actual computed styles instead.
    context.sandbox = document.createElement("iframe");
    try {
      const png = await domToPng(context);
      if (readableView(root).text !== initialText && !root.querySelector("video,audio"))
        return { ...view, incomplete: true };
      if (png.length <= maxImage && png.startsWith("data:image/png;base64,iVBORw0KGgo")) {
        view.png = png;
        view.width = width;
      } else view.incomplete = true;
    } finally {
      destroyContext(context);
    }
  } catch {
    view.incomplete = true;
  }
  return view;
}
