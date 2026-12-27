import { renderedFlow, retainedOutline } from "./rendered-diagram";

/** Only the text and pixels of this reading session cross a component's frame boundary. */
export interface ReadingSnapshot {
  text: string;
  png?: string;
  width?: number;
  incomplete?: boolean;
}
export interface ExportFigure extends ReadingSnapshot {
  ordinal: number;
  component_id: string;
  artifact_hash: string;
}
export interface DocumentReading {
  document_id: string;
  figures: ExportFigure[];
  expected_revision?: string | null;
  expected_head?: string | null;
  locale?: "zh-CN" | "en" | "fr";
}

export const captureMessage = "openclass-reading-snapshot";
export const maxText = 64000;
export const maxImage = 8 * 1024 * 1024;
const pngPrefix = "data:image/png;base64,";

export function validSnapshot(value: unknown): value is ReadingSnapshot {
  if (!value || typeof value !== "object") return false;
  const v = value as ReadingSnapshot;
  return (
    typeof v.text === "string" &&
    v.text.length <= maxText &&
    (v.width === undefined ||
      (Number.isInteger(v.width) && v.width > 0 && v.width <= 16000)) &&
    (v.incomplete === undefined || typeof v.incomplete === "boolean") &&
    (v.png === undefined ||
      (typeof v.png === "string" &&
        v.png.startsWith(pngPrefix + "iVBORw0KGgo") &&
        v.png.length <= maxImage))
  );
}

export function requestFrameView(
  frame: HTMLIFrameElement,
  channel: string,
  image: boolean,
): Promise<ReadingSnapshot> {
  return new Promise((resolve, reject) => {
    const link = new MessageChannel();
    const finish = () => {
      clearTimeout(timer);
      link.port1.close();
    };
    const timer = setTimeout(
      () => {
        finish();
        reject(Error("Reading view unavailable"));
      },
      image ? 9000 : 2500,
    );
    link.port1.onmessage = (event) => {
      finish();
      if (validSnapshot(event.data)) resolve(event.data);
      else reject(Error("Invalid reading view"));
    };
    if (!frame.contentWindow) {
      finish();
      reject(Error("Reading view closed"));
      return;
    }
    frame.contentWindow.postMessage(
      { type: captureMessage, channel, image },
      "*",
      [link.port2],
    );
  });
}

function visible(el: Element) {
  if (
    el.matches(
      "script, style, template, noscript, [hidden], [aria-hidden=true]",
    )
  )
    return false;
  const style = getComputedStyle(el);
  return (
    style.visibility !== "hidden" &&
    (el.getClientRects().length > 0 || style.display === "contents")
  );
}
function name(el: Element): string {
  const keys = el.getAttribute("aria-labelledby")?.trim().split(/\s+/) ?? [];
  const associated = keys
    .map((k) => el.ownerDocument.getElementById(k)?.textContent)
    .filter(Boolean)
    .join(" ");
  return (
    el.getAttribute("aria-label") ||
    associated ||
    el.getAttribute("title") ||
    ""
  ).trim();
}
function controlLabel(
  el: HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement,
) {
  return (
    name(el) ||
    el.labels?.[0]?.innerText.trim() ||
    el.getAttribute("placeholder") ||
    el.name
  );
}

export function readableView(root: HTMLElement): ReadingSnapshot {
  for (const source of root.querySelectorAll("[data-oc-readout]"))
    source.dispatchEvent(new Event("openclass-read-view"));
  // A native choice and its associated labels describe one answer. Keep the
  // position of the visible label, including when the input lives elsewhere.
  const choiceLabels = new Map<HTMLInputElement, HTMLLabelElement[]>();
  for (const label of root.querySelectorAll("label")) {
    const choice = label.control;
    if (
      choice instanceof HTMLInputElement &&
      (choice.type === "radio" || choice.type === "checkbox") &&
      root.contains(choice) &&
      visible(label) &&
      !label.closest("[hidden],[aria-hidden=true]") &&
      label.innerText.trim()
    ) {
      const labels = choiceLabels.get(choice) ?? [];
      labels.push(label);
      choiceLabels.set(choice, labels);
    }
  }
  const lines: string[] = [];
  let inline = "",
    size = 0;
  const flush = () => {
    const line = inline.trim();
    if (line) lines.push(line);
    inline = "";
  };
  const append = (v: string) => {
    if (v) {
      inline += v;
      size += v.length;
    }
  };
  function visit(node: Node) {
    if (size > maxText) return;
    if (node.nodeType === Node.TEXT_NODE) {
      append((node.textContent || "").replace(/\s+/g, " "));
      return;
    }
    if (!(node instanceof Element) || !visible(node)) return;
    if (node instanceof HTMLLabelElement && node.control instanceof HTMLInputElement) {
      const labels = choiceLabels.get(node.control);
      if (labels?.includes(node)) {
        if (node === labels[0]) {
          flush();
          const title = [...new Set(labels.map((label) => label.innerText.trim()))].join(" ");
          append((node.control.checked ? "☑ " : "☐ ") + title);
          flush();
        }
        return;
      }
    }
    if (node instanceof HTMLInputElement && choiceLabels.has(node)) return;
    const tag = node.localName,
      role = node.getAttribute("role");
    const block =
      /^(address|article|aside|br|div|dl|dt|dd|fieldset|figcaption|figure|h[1-6]|label|li|ol|p|section|table|tr|ul)$/.test(
        tag,
      );
    if (block) flush();
    if (tag === "svg" && !node.hasAttribute("data-oc-outline")) {
      const config = (
        window as Window & {
          __OC_BOARD__?: { spec?: { engine: string; payload: unknown } };
        }
      ).__OC_BOARD__?.spec;
      if (config?.engine === "markmap" && typeof config.payload === "string") {
        const outline = retainedOutline(node, config.payload);
        if (outline) {
          flush();
          append(outline);
          flush();
          return;
        }
      }
    }
    const state = node.getAttribute("data-oc-state");
    if (state) {
      flush();
      append(state);
      flush();
    }
    const outline =
      node.getAttribute("data-oc-outline") ||
      (tag === "svg" && node.hasAttribute("aria-roledescription")
        ? renderedFlow(node)
        : undefined);
    if (
      node.hasAttribute("data-oc-choices") &&
      node.querySelector("[role=combobox]")
    ) {
      const selected =
        node.querySelector("[role=combobox]")?.textContent?.trim() || "";
      let labels: unknown;
      try {
        labels = JSON.parse(node.getAttribute("data-oc-choices") || "[]");
      } catch {
        labels = [];
      }
      if (
        Array.isArray(labels) &&
        labels.every((label) => typeof label === "string")
      ) {
        flush();
        append(
          [node.getAttribute("data-oc-label"), selected]
            .filter(Boolean)
            .join(" = "),
        );
        flush();
        append(
          labels
            .map((label) => (label === selected ? "☑ " : "☐ ") + label)
            .join("  "),
        );
        flush();
        return;
      }
    }
    if (outline) append(outline);
    else if (
      node instanceof HTMLInputElement ||
      node instanceof HTMLSelectElement ||
      node instanceof HTMLTextAreaElement
    ) {
      if (
        node instanceof HTMLInputElement &&
        ["hidden", "file", "password", "button", "submit"].includes(node.type)
      )
        return;
      const label = controlLabel(node);
      if (
        node instanceof HTMLInputElement &&
        ["checkbox", "radio"].includes(node.type)
      ) {
        flush();
        append((node.checked ? "☑ " : "☐ ") + (label || node.value));
        flush();
      } else {
        const v =
          node instanceof HTMLSelectElement
            ? Array.from(node.selectedOptions, (o) => o.text).join(", ")
            : node.value;
        flush();
        append(
          [label, node.getAttribute("aria-valuetext") || v]
            .filter(Boolean)
            .join(" = "),
        );
        flush();
        if (node instanceof HTMLSelectElement) {
          append(
            Array.from(node.options)
              .filter((o) => !o.hidden && !o.parentElement?.hidden)
              .map((o) => (o.selected ? "☑ " : "☐ ") + o.text)
              .join("  "),
          );
          flush();
        }
      }
    } else if (
      role === "radio" ||
      role === "checkbox" ||
      role === "switch" ||
      role === "tab" ||
      node.hasAttribute("aria-pressed")
    ) {
      const selected = ["aria-checked", "aria-selected", "aria-pressed"].some(
        (attr) => node.getAttribute(attr) === "true",
      );
      if (
        selected ||
        role === "radio" ||
        role === "checkbox" ||
        role === "switch"
      ) {
        flush();
        append(
          (selected ? "☑ " : "☐ ") + (name(node) || node.textContent || ""),
        );
        flush();
      }
    } else if (
      role === "slider" ||
      role === "spinbutton" ||
      role === "combobox"
    ) {
      flush();
      append(
        [
          name(node),
          node.getAttribute("aria-valuetext") ||
            node.getAttribute("aria-valuenow") ||
            node.textContent?.trim(),
        ]
          .filter(Boolean)
          .join(" = "),
      );
      flush();
    } else if (tag === "math-field") {
      flush();
      append(
        String(
          (node as HTMLElement & { value?: string }).value ||
            node.textContent ||
            "",
        ),
      );
      flush();
    } else if (node instanceof HTMLMediaElement) {
      flush();
      append(
        [name(node) || tag, node.currentTime.toFixed(1) + " s"].join(" · "),
      );
      flush();
    } else if (tag === "img") append(node.getAttribute("alt") || "");
    else if (tag === "svg") {
      const labels = Array.from(
        node.querySelectorAll("title,desc,text,foreignObject"),
      )
        .map((n) => n.textContent?.trim())
        .filter(Boolean);
      flush();
      append([...new Set(labels)].join(" · "));
      flush();
    } else if (node.matches(".maplibregl-marker")) {
      flush();
      append(name(node) || node.textContent?.trim() || "");
      flush();
    } else if (tag === "tr") {
      append(
        Array.from((node as HTMLTableRowElement).cells)
          .map((cell) => cell.innerText.trim())
          .join("\t"),
      );
    } else if (tag !== "button" && tag !== "iframe" && tag !== "canvas") {
      for (const child of node.childNodes) visit(child);
    }
    if (block) flush();
  }
  visit(root);
  flush();
  for (let index = lines.length - 1; index >= 2; index--) {
    if (lines[index] === lines[index - 2] + " = " + lines[index - 1]) {
      lines.splice(index - 2, 2);
      index -= 2;
    }
  }
  const text = lines.join("\n");
  return text.length > maxText
    ? { text: text.slice(0, maxText - 2) + "\n…", incomplete: true }
    : { text };
}
