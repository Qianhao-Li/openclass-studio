import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { basename, dirname, resolve } from "node:path";
import { createInterface } from "node:readline";
import { chromium } from "playwright";

const [stylesheetFile, pageLayoutFile] = process.argv.slice(2);
const root = new URL("../", import.meta.url);
const requireWeb = createRequire(new URL("apps/web/package.json", root));
const katex = requireWeb("katex");
requireWeb("katex/contrib/mhchem");
const katexCss = requireWeb.resolve("katex/dist/katex.min.css");
const layout = JSON.parse(readFileSync(pageLayoutFile, "utf8"));
const css = readFileSync(katexCss, "utf8").replace(/url\((?:["']?)(fonts\/[^)'"]+)(?:["']?)\)/g, (_, name) => {
  const font = readFileSync(resolve(dirname(katexCss), "fonts", basename(name)));
  return "url(data:font/" + name.split(".").pop() + ";base64," + font.toString("base64") + ")";
}) + "\n" + readFileSync(stylesheetFile, "utf8").replace(/^\s*@import[^;]+;/gm, "");

const browser = await chromium.launch({
  ...(process.env.OPENCLASS_TEST_CHROME_CHANNEL === "chrome" ? { channel: "chrome" } : {}),
  args: [
    "--disable-background-networking",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--proxy-server=http://127.0.0.1:1",
  ],
  timeout: 6500,
});

try {
  const context = await browser.newContext({ offline: true, serviceWorkers: "block", viewport: { width: 1540, height: 960 } });
  await context.route("**/*", route => route.abort());
  const page = await context.newPage();
  await page.setContent('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:; font-src data:">' +
    '<main class="word-editor__page"><div class="word-editor__content ProseMirror" translate="no"></div></main>');
  await page.addStyleTag({ content: css + '\nbody{margin:0}main.word-editor__page{box-sizing:border-box;overflow:hidden}' +
    '.word-editor__content{box-sizing:border-box}[data-checked-block]{display:contents}' +
    '.word-editor__page--columns-2 [data-checked-block] > *{break-inside:avoid}' });
  for await (const line of createInterface({ input: process.stdin, crlfDelay: Infinity })) {
    try {
      const input = JSON.parse(line);
      const size = layout.sizes[input.settings.page_size] ?? layout.sizes.a4;
      const margin = layout.margins[input.settings.margin_preset] ?? layout.margins.normal;
      const width = input.settings.orientation === "landscape" ? size.height : size.width;
      const { formulas, blocks } = await page.evaluate(prepare, { ...input, width, margin });
      const rendered = formulas.map(({ latex, display }) => {
        try {
          return { html: katex.renderToString(latex, {
            displayMode: display, throwOnError: true, strict: "ignore", trust: false, maxExpand: 1000, maxSize: 100,
          }) };
        } catch (error) {
          return { error: String(error.message).slice(0, 400) };
        }
      });
      const measurements = await page.evaluate(measure, rendered);
      const math = formulas.map((formula, i) => ({ ...formula, error: rendered[i].error ?? "" }));
      const result = { math, blocks, ...measurements };
      if (input.settings.responsive_review) {
        result.viewports = [{ width, issues: measurements.issues }];
        const narrow = 360;
        await page.setViewportSize({ width: narrow, height: 800 });
        try {
          await page.evaluate(prepare, { ...input, width: narrow, margin: { ...margin, paddingX: 16 } });
          const mobile = await page.evaluate(measure, rendered);
          result.viewports.push({ width: narrow, issues: mobile.issues });
        } finally {
          await page.setViewportSize({ width: 1540, height: 960 });
        }
      }
      process.stdout.write(JSON.stringify(result) + "\n");
      await page.locator(".word-editor__content").evaluate(element => element.replaceChildren());
    } catch {
      process.stdout.write(JSON.stringify({ unavailable: true }) + "\n");
    }
  }
} finally {
  await browser.close();
}

function prepare({ html, width, settings, margin }) {
  const page = document.querySelector(".word-editor__page");
  const root = document.querySelector(".word-editor__content");
  page.style.width = width + "px";
  page.classList.toggle("word-editor__page--columns-2", settings.columns === 2);
  root.style.padding = margin.paddingY + "px " + margin.paddingX + "px";
  root.innerHTML = html;
  root.style.columnGap = settings.column_gap_mm == null ? "" : settings.column_gap_mm + "mm";
  for (const index of settings.single_blocks ?? []) {
    if (root.children[index]) root.children[index].style.columnSpan = "all";
  }
  root.querySelectorAll("table").forEach(table => {
    const wrapper = document.createElement("div");
    wrapper.className = "tableWrapper";
    table.replaceWith(wrapper);
    wrapper.append(table);
  });
  window.scrollTo(0, 0);
  const formulas = Array.from(root.querySelectorAll('[data-type$="-math"][data-latex]'), element => ({
    block: Number(element.closest("[data-checked-block]").dataset.checkedBlock),
    latex: element.dataset.latex,
    display: element.dataset.type === "block-math",
  }));
  const blocks = Array.from(root.querySelectorAll("[data-checked-block]"), block => {
    const text = [];
    let line = "";
    const boundary = () => {
      if (line) text.push(line);
      line = "";
    };
    const visit = node => {
      if (node.nodeType === Node.TEXT_NODE) {
        line += node.textContent;
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return;
      if (node.matches("pre, code, [data-latex], [hidden], br") ||
          (node !== block && !node.checkVisibility({ opacityProperty: true, visibilityProperty: true,
            contentVisibilityAuto: false }) && getComputedStyle(node).display !== "contents")) {
        boundary();
        return;
      }
      const separate = node.matches("p, li, td, th, blockquote, h1, h2, h3, h4, h5, h6");
      if (separate) boundary();
      for (const child of node.childNodes) visit(child);
      if (separate) boundary();
    };
    visit(block);
    boundary();
    return { block: Number(block.dataset.checkedBlock), text };
  });
  return { formulas, blocks };
}

function measure(rendered) {
  const root = document.querySelector(".word-editor__content");
  root.querySelectorAll('[data-type$="-math"][data-latex]').forEach((element, index) => {
    const block = element.dataset.type === "block-math";
    element.classList.add("tiptap-mathematics-render");
    if (rendered[index].error) {
      element.textContent = element.dataset.latex;
      element.classList.add(block ? "block-math-error" : "inline-math-error");
      return;
    }
    if (!block) {
      element.innerHTML = rendered[index].html;
      return;
    }
    const inner = document.createElement("div");
    inner.className = "block-math-inner";
    inner.innerHTML = rendered[index].html;
    element.replaceChildren(inner);
  });
  return document.fonts.ready.then(() => {
    const issues = new Map();
    const targets = root.querySelectorAll(".katex-html :is(.base,.katex-base), img[src^='data:'], table, [data-type='resource-visual-block'], [data-type='interactive-visual-block']");
    for (const element of targets) {
      const owner = element.closest("[data-checked-block]");
      const key = owner?.dataset.checkedBlock;
      if (key === undefined) continue;
      const box = element.getBoundingClientRect();
      if (box.width < 2 || box.height < 2 || !element.checkVisibility({ visibilityProperty: true })) continue;
      let clip = null;
      let xRange = [box.left, box.right];
      let yRange = [box.top, box.bottom];
      for (let ancestor = element.parentElement; ancestor; ancestor = ancestor.parentElement) {
        if (!ancestor.clientWidth || !ancestor.clientHeight) continue;
        const style = getComputedStyle(ancestor);
        const bound = ancestor.getBoundingClientRect();
        const x = bound.left + ancestor.clientLeft;
        const y = bound.top + ancestor.clientTop;
        const outsideX = unreachable(...xRange, x, ancestor.clientWidth, ancestor.scrollWidth, ancestor.scrollLeft, style.overflowX);
        const outsideY = unreachable(...yRange, y, ancestor.clientHeight, ancestor.scrollHeight, ancestor.scrollTop, style.overflowY);
        if (outsideX > 3 || outsideY > 3) {
          clip = { kind: "clipped", pixels: Math.ceil(Math.max(outsideX, outsideY)) };
          break;
        }
        if (scrolls(style.overflowX) && ancestor.scrollWidth > ancestor.clientWidth) xRange = [x, x + ancestor.clientWidth];
        if (scrolls(style.overflowY) && ancestor.scrollHeight > ancestor.clientHeight) yRange = [y, y + ancestor.clientHeight];
        if (ancestor === root) break;
      }
      if (!clip && !issues.has(key)) {
        const x = box.left + box.width / 2;
        // Test every center, but keep adjacent expressions in the same viewport.
        let y = box.top + box.height / 2;
        if (y < 0 || y >= innerHeight) {
          window.scrollTo({ top: scrollY + y - innerHeight / 2 });
          y = element.getBoundingClientRect().top + box.height / 2;
        }
        if (coveredByAnotherBlock(owner, x, y)) clip = { kind: "covered" };
      }
      if (clip && (!issues.has(key) || (issues.get(key).pixels ?? 0) < (clip.pixels ?? 0)))
        issues.set(key, { block: Number(key), ...clip });
    }
    return { issues: [...issues.values()] };
  });

  function coveredByAnotherBlock(owner, x, y) {
    if (document.elementFromPoint(x, y)?.closest("[data-checked-block]") === owner) return false;
    // Hit testing may include transparent elements and zero-height math
    // positioning spans. Walk through them to the first visible box at this point.
    for (const hit of document.elementsFromPoint(x, y)) {
      const block = hit.closest("[data-checked-block]");
      if (!block) continue;
      if (block === owner) return false;
      if (!hit.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
      for (const rect of hit.getClientRects()) {
        if (x >= rect.left && x < rect.right && y >= rect.top && y < rect.bottom) return true;
      }
    }
    return false;
  }

  function unreachable(start, end, bound, available, total, offset, overflow) {
    if (overflow === "visible" || available === 0) return 0;
    const scrollable = scrolls(overflow);
    const min = scrollable ? bound - offset : bound;
    const max = scrollable ? bound + total - offset : bound + available;
    // A descendant of a scroll container may move into view. Geometry beyond
    // either reachable end remains clipped even when the reader scrolls.
    return Math.max(0, min - start, end - max);
  }

  function scrolls(overflow) {
    return overflow === "auto" || overflow === "scroll";
  }
}
