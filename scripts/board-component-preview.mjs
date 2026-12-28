import { readParameterChanges, readCombinedInputs, readQuizFeedback } from "./board-input-readings.mjs";
import { chromium } from "playwright";
import { text } from "node:stream/consumers";

import fs from "node:fs/promises";
import path from "node:path";
import { availableParallelism } from "node:os";

const browser = await chromium.launch({
  ...(process.env.OPENCLASS_TEST_CHROME_CHANNEL === "chrome" ? { channel: "chrome" } : {}),
  args: [
    "--disable-background-networking",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
  ],
});
async function render(html, readings = false) {
  const context = await browser.newContext({
    offline: true,
    viewport: { width: 820, height: 660 },
    // The blank offline context has no registrations; every navigation is intercepted below.
    // Injecting Playwright's service-worker stub into an opaque course frame raises SecurityError in Chrome.
  });
  try {
    const page = await context.newPage();
    const previewUrl = "https://board-preview.invalid/";
    // Archived renderers may use secure-context APIs such as crypto.randomUUID.
    // Fulfil the host document in memory. Course frames stay opaque and offline.
    await context.route("**/*", (route) => {
      const request = route.request();
      if (
        request.url() === previewUrl &&
        request.isNavigationRequest() &&
        request.frame() === page.mainFrame()
      ) {
        return route.fulfill({
          contentType: "text/html; charset=utf-8",
          body: '<iframe sandbox="allow-scripts" style="width:800px;height:600px;border:0"></iframe>',
        });
      }
      return /^(data:|blob:|about:)/.test(request.url()) ? route.continue() : route.abort();
    });
    await page.goto(previewUrl, { waitUntil: "domcontentloaded" });
    await page.locator("iframe").evaluate((el, src) => {
      el.srcdoc = src;
    }, html);
    const body = page.frameLocator("iframe").locator("#board-component");
    await body.waitFor();
    await body.evaluate(
      (el) =>
        new Promise((resolve, reject) => {
          const deadline = performance.now() + 14000;
          function check() {
            if (el.dataset.error) reject(new Error("Component failed to render"));
            else if (
              window.__OC_READY__ &&
              el.children.length &&
              el.getBoundingClientRect().height > 20
            )
              requestAnimationFrame(resolve);
            else if (performance.now() > deadline) reject(new Error("Component is not ready"));
            else setTimeout(check, 40);
          }
          check();
        }),
    );
    if (process.argv.includes("--readout")) {
      const snapshot = async () => ({
        text: (await body.innerText()).slice(0, 12000),
        controls: await body
          .locator("button,input,select,[role=radio],[role=checkbox]")
          .evaluateAll((nodes) =>
            nodes
              .slice(0, 64)
              .map((n) =>
                (
                  n.getAttribute("aria-label") ||
                  n.innerText ||
                  n.getAttribute("placeholder") ||
                  n.tagName
                )
                  .trim()
                  .slice(0, 90),
              ),
          ),
      });
      const inspectPresentation = process.argv.includes("--presentation") || process.argv.includes("--presentation-images");
      const images = [];
      async function inspectViewport(width) {
        await page.setViewportSize({ width, height: 640 });
        await page.locator("iframe").evaluate((el, w) => { el.style.width = w + "px"; }, width - 20);
        await body.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
        const evidence = await body.evaluate(el => {
          const visible = Array.from(el.querySelectorAll("canvas,svg path,svg rect,svg circle,img")).filter(node => {
            const box = node.getBoundingClientRect(); return box.width > 0 && box.height > 0;
          });
          return { graphics: visible.length,
            ...(el.querySelector(".oc-composition .bp-error,.oc-composition [role=alert]") ? { invalid: true } : {}),
            overflow: el.scrollWidth > innerWidth + 2,
            reading: window.__ocReadView?.() ?? null };
        });
        if (process.argv.includes("--presentation-images")) {
          const bytes = await page.screenshot({ type: "png", animations: "disabled" });
          images.push("data:image/png;base64," + bytes.toString("base64"));
        }
        return { width, ...evidence };
      }
      const viewports = inspectPresentation ? [await inspectViewport(740), await inspectViewport(360)] : [];
      const initial = await snapshot();
      const activity = inspectPresentation ? await body.evaluate(
        () => window.__OC_BOARD__?.spec?.engine === "activity" ? window.__OC_BOARD__.spec.payload.kind : null,
      ) : null;
      let playback;
      if (inspectPresentation && await body.locator("[data-oc-wave]").count()) {
        playback = true;
        for (const wave of await body.locator("[data-oc-wave]").all()) {
          const motion = wave.locator("svg.bp-plane path").last();
          const slider = wave.locator('input[type="range"]');
          const play = wave.locator("button").first();
          const reset = wave.locator("button").last();
          const start = await motion.getAttribute("d");
          await play.click({timeout: 1500});
          await wave.evaluate(el => new Promise(resolve => {
            const seek = el.querySelector('input[type="range"]');
            const end = performance.now()+1200;
            function tick() {
              if (Number(seek.value)>0 || performance.now()>end) resolve();
              else requestAnimationFrame(tick);
            }
            requestAnimationFrame(tick);
          }));
          await play.click({timeout: 1500});
          playback &&= Number(await slider.inputValue()) > 0 && (await motion.getAttribute("d")) !== start;
          await reset.click({timeout: 1500});
          await slider.press("ArrowRight");
          playback &&= Number(await slider.inputValue()) > 0 && (await motion.getAttribute("d")) !== start;
          await reset.click({timeout: 1500});
          playback &&= Number(await slider.inputValue()) === 0;
        }
      }
      const feedback = activity === "quiz" ? await readQuizFeedback(body) : null;
      const interactions = inspectPresentation ? await readParameterChanges(body,page) : [];
      const combined = activity === "calculator" ? await readCombinedInputs(body, interactions) : null;
      const options = body.getByRole("radio");
      let switched;
      if ((await options.count()) > 1) {
        const second = options.nth(1);
        if ((await second.isEnabled()) && (await second.isVisible())) {
          await second
            .click({ timeout: 1500 })
            .then(async () => {
              await body.evaluate(
                () =>
                  new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))),
              );
              switched = await snapshot();
            })
            .catch(() => {});
        }
      }
      return inspectPresentation ? { initial, switched, viewports, images, interactions, ...(playback !== undefined && {playback}), ...(combined && { combined }), ...(feedback && { feedback }) } : { initial, switched };
    } else {
      await body.evaluate(async (el) => {
        await document.fonts.ready;
        await Promise.allSettled(
          [...el.querySelectorAll("img")].map((i) => {
            i.loading = "eager";
            return i.decode();
          }),
        );
      });
      const height = await body.evaluate((el) =>
        Math.min(3000, Math.ceil(el.getBoundingClientRect().height) + 8),
      );
      await page.setViewportSize({
        width: 820,
        height: Math.max(660, height + 24),
      });
      await page.locator("iframe").evaluate((frame, px) => {
        frame.style.height = px + "px";
      }, height);
      const png = await body.screenshot({ type: "png", animations: "disabled" });
      const view = readings
        ? await body.evaluate(
            () =>
              window.__ocReadView?.() ?? {
                text: document.getElementById("board-component").innerText,
              },
          )
        : {};
      return { ...view, png: png.toString("base64") };
    }
  } finally {
    await context.close();
  }
}

try {
  if (process.argv[2] === "--batch-readings") {
    const directory = process.argv[3];
    const documents = (await fs.readdir(directory)).filter((name) =>
      /^[0-9a-f]{64}\.html$/.test(name),
    );
    const queue = documents.values();
    async function worker() {
      for (const name of queue) {
        const file = path.join(directory, name);
        try {
          const result = await render(await fs.readFile(file, "utf8"), true);
          await fs.writeFile(file + ".json", JSON.stringify(result));
        } catch {
          // A missing figure only affects its own part of the document.
        }
      }
    }
    const count = Math.min(documents.length, 4, Math.max(1, Math.floor(availableParallelism() / 2)));
    await Promise.all(Array.from({ length: count }, worker));
  } else {
    process.stdout.write(
      JSON.stringify(await render(await text(process.stdin), process.argv.includes("--reading"))),
    );
  }
} finally {
  await browser.close();
}
