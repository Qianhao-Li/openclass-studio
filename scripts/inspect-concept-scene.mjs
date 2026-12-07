import { chromium } from "playwright";
import { text } from "node:stream/consumers";

const request = JSON.parse(await text(process.stdin));
const browser = await chromium.launch({
  args: ["--disable-background-networking", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"],
});
try {
  const context = await browser.newContext({
    javaScriptEnabled: false, offline: true, serviceWorkers: "block",
    viewport: { width: 700, height: 600 },
  });
  await context.route("**/*", route => route.abort());
  const page = await context.newPage();
  await page.setContent(request.html);
  const panels = page.locator("figure.panel");
  const controls = page.getByRole("radio");
  const readings = [];
  const images = [];
  const problems = new Set();
  if (await panels.count() !== request.panel_count) problems.add("Missing case");
  for (const width of [340, 700]) {
    await page.setViewportSize({ width, height: 600 });
    for (let i = 0; i < request.panel_count; i++) {
      if (request.view === "switch") {
        await page.locator('label[for="v' + i + '"]').click({ timeout: 2500 });
        if (!(await controls.nth(i).isChecked()) || await page.locator("figure.panel:visible").count() !== 1)
          problems.add("Control did not select exactly one case");
      }
      const panel = panels.nth(i);
      if (!(await panel.isVisible())) { problems.add("Case is not visible"); continue; }
      const row = await panel.evaluate(el => {
        const svg = el.querySelector("svg"), box = svg.getBoundingClientRect();
        const clippedLabels = [...svg.querySelectorAll("text")].filter(label => {
          const r = label.getBoundingClientRect();
          return r.width && (r.left < box.left-1 || r.right > box.right+1 || r.top < box.top-1 || r.bottom > box.bottom+1);
        }).map(label => label.textContent);
        const clippedShapes = [...svg.querySelectorAll("circle,rect,path")].filter(shape => {
          const r = shape.getBoundingClientRect();
          return r.left < box.left-1 || r.right > box.right+1 || r.top < box.top-1 || r.bottom > box.bottom+1;
        }).length;
        return { label: el.querySelector("h3").textContent, caption: el.querySelector("figcaption").textContent, clippedShapes,
          glyphs: svg.querySelectorAll("circle,rect,path").length, clippedLabels,
          overflowing: document.documentElement.scrollWidth > innerWidth + 1 };
      });
      if (!row.glyphs || row.overflowing || row.clippedShapes || row.clippedLabels.length) problems.add("Unreadable case " + row.label);
      if (width === 700) {
        readings.push(row);
        if (request.images) images.push("data:image/png;base64," + (await panel.screenshot()).toString("base64"));
      }
    }
  }
  process.stdout.write(JSON.stringify({ usable: !problems.size, problem: [...problems].join(", "), readings, images }));
} finally {
  await browser.close();
}
