import { Schema } from "@tiptap/pm/model";
import { BoardProjection } from "../../../packages/studio-ui/src/lib/editor-document-change-gate";
import { decodeCourseView } from "../../../packages/studio-ui/src/lib/course-view-transport";
import { streamRequest } from "../../../packages/studio-ui/src/lib/api";
import { markdownToChatHtml } from "../../../packages/studio-ui/src/lib/markdown";
import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

async function openLocalCourses(page: Page) {
  await page.getByRole("button", { name: "OpenClass User Avatar", exact: true }).click();
  await page.getByRole("menuitem", { name: "Courses on this device", exact: true }).click();
}

async function createLocalCourse(page: Page) {
  const previous = new URL(page.url()).searchParams.get("lesson");
  const loaded = page.waitForResponse(response => {
    const selected = new URL(page.url()).searchParams.get("lesson");
    const target = new URL(response.url());
    return Boolean(selected && selected !== previous && target.pathname === "/api/course-package" && target.searchParams.get("lesson_id") === selected);
  });
  await page.getByRole("button", { name: "New course", exact: true }).click();
  await (await loaded).finished();
  await expect(page.locator(".ProseMirror").first()).toHaveAttribute("contenteditable", "true");
  await expect(page.locator(".ProseMirror").first()).toBeEmpty();
}

test("local teaching memory is editable and reversible",async ({page})=>{
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const open=async()=>{
    await page.getByRole("button",{name:"OpenClass User Avatar"}).click();
    await page.getByRole("menuitem",{name:"Learning memory"}).click();
  };
  await open();
  const dialog=page.getByRole("dialog",{name:"Learning memory"});
  await dialog.getByRole("button",{name:"Add memory"}).click();
  await dialog.getByLabel("What should your teacher keep in mind?").fill("Inverse examples before theory.");
  await dialog.getByRole("button",{name:"Save",exact:true}).click();
  await expect(dialog.getByText("Inverse examples before theory.")).toBeVisible();
  await page.reload();
  await open();
  await expect(dialog.getByText("Inverse examples before theory.")).toBeVisible();
  await dialog.getByRole("button",{name:"Skill progress across lessons"}).click();
  await dialog.getByLabel("Show untested skills").check();
  await expect(dialog.getByText("simple past",{exact:true})).toBeVisible();
  page.once("dialog", d=>d.accept());
  await dialog.getByRole("button",{name:"Forget",exact:true}).click();
  await expect(dialog.getByText("Inverse examples before theory.")).toHaveCount(0);
});

test("a fresh Studio course shows Astra without granting model access", async ({ page }) => {
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  await expect(page.getByTestId("codex-model-settings-button")).toContainText("GPT 6.3 Astra");
  await page.reload();
  await expect(page.getByTestId("codex-model-settings-button")).toContainText("GPT 6.3 Astra");
});

test("opening a local course keeps the board at the top despite a saved teaching highlight", async ({ page }) => {
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const paragraphs = Array.from({ length: 52 }, (_, i) => `Opening board paragraph ${i + 1}`);
  await page.route("**/api/course-package*", async route => {
    const course = await (await route.fetch()).json();
    const lesson = course.lessons[0];
    const board = lesson.board_document;
    board.content_text = paragraphs.join("\n\n");
    board.content_json = {
      type: "doc",
      content: paragraphs.map(text => ({ type: "paragraph", content: [{ type: "text", text }] })),
    };
    board.content_html = "";
    const graph = lesson.history_graph;
    const head = graph.commits.find((commit: { id: string }) => commit.id === graph.branches[graph.current_branch].head_commit_id);
    head.metadata = {
      ...head.metadata,
      assistant_message: "Explanation of the last paragraph",
      board_explanation_directive: { status: "approved" },
      resolved_focus: { source: "board", document_id: board.id, lesson_id: lesson.id, excerpt: paragraphs.at(-1) },
    };
    await route.fulfill({ json: course });
  });
  const board = page.locator("[data-board-scroll-container]");
  await page.reload();
  await expect(board.locator("[data-teaching-focus]")).toHaveText(paragraphs[51]);
  await expect(board.locator(".ProseMirror p").first()).toBeInViewport();
  expect(await board.evaluate(area => area.scrollTop)).toBe(0);
  await board.evaluate(area => { area.scrollTop = 400; });
  await page.getByPlaceholder("Send a message to OpenClass...").fill("Reading here");
  expect(await board.evaluate(area => area.scrollTop)).toBe(400);
});

test.describe("narrow Studio", () => {
  test.use({ hasTouch: true });
  test("local reading opens both panes on mobile and keeps the draft when toggling chat", async ({ page }) => {
    await page.goto("/studio");
    await openLocalCourses(page);
    await createLocalCourse(page);
    const editor = page.locator(".ProseMirror").first();
    const board = page.locator("[data-board-scroll-container]");
    const chat = page.locator("[data-chat-scroll-area]");
    const input = page.getByPlaceholder("Send a message to OpenClass...");
    const button = (name: string) => page.getByRole("button", { name, exact: true });
    const saved = page.waitForResponse(response => response.url().includes("/document/save") && response.request().method() === "POST");
    await editor.fill("A saved paragraph on the board.");
    expect((await saved).ok()).toBeTruthy();
    await expect(chat).toBeInViewport();
    await button("Collapse chat").press("Enter");
    await expect(chat).toBeHidden();
    expect((await board.boundingBox())!.width).toBe(page.viewportSize()!.width);
    await button("Expand chat").press("Space");
    await expect(chat).toBeInViewport();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.reload();
    await expect(editor).toContainText("A saved paragraph on the board.");
    const writes: string[] = [];
    page.on("request", request => {
      if (request.method() === "POST" && /\/document\/save|\/chat\//.test(request.url())) writes.push(request.url());
    });
    await expect(chat).toBeInViewport();
    await expect(button("Expand top and editor toolbar")).toBeInViewport();
    expect((await board.boundingBox())!.width).toBe(390);
    expect(await board.evaluate(el => el.scrollWidth)).toBe(390);
    const divider = page.getByRole("separator", { name: "Adjust Chatbot height" });
    const initial = Number(await divider.getAttribute("aria-valuenow"));
    await divider.press("ArrowUp");
    await expect(divider).toHaveAttribute("aria-valuenow", String(initial + 24));
    await page.setViewportSize({ width: 844, height: 390 });
    await expect(chat).toBeInViewport();
    await expect(page.getByRole("separator", { name: "Adjust Chatbot width" })).toBeVisible();
    expect((await board.boundingBox())!.width).toBeLessThan(844);
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(divider).toHaveAttribute("aria-valuenow", String(initial + 24));
    await input.fill("Unsent question");
    await input.press("Escape");
    await expect(button("Expand chat")).toBeFocused();
    await button("Expand chat").click();
    await button("Expand top and editor toolbar").click();
    await expect(page.locator(".word-editor__toolbar")).toBeInViewport();
    await expect(chat).toBeInViewport();
    await button("Collapse top and editor toolbar").click();
    await expect(input).toHaveValue("Unsent question");
    await button("Collapse chat").click();
    await expect(editor).toBeInViewport();
    expect(writes).toEqual([]);
  });
});

test("a redrawn source chart can be read and reopened in the offline course", async ({ page, context }) => {
  await context.route("**/*", route => {
    const host = new URL(route.request().url()).hostname;
    return ["127.0.0.1", "localhost"].includes(host) ? route.continue() : route.abort();
  });
  const root = path.resolve(__dirname, "../../..");
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "studio-source-figure-"));
  try {
    const fixture = path.join(folder, "chart.ridoc");
    execFileSync(path.join(root, ".venv/bin/python"),
      [path.join(root, "apps/api/tests/test_studio_source_figure.py"), fixture],
      { cwd: root, env: { ...process.env, PYTHONPATH: path.join(root, "apps/api") } });
    let continueFigure!: () => void;
    const delayedFigure = new Promise<void>(resolve => { continueFigure = resolve; });
    await page.route("**/interactive-artifacts/*", async route => {
      await delayedFigure;
      await route.fallback();
    });
    await page.goto("/studio");
    await openLocalCourses(page);
    await page.getByLabel("Import RIDOC file").setInputFiles(fixture);
    const editor = page.locator(".ProseMirror").first();
    const figure = editor.locator('[data-type="interactive-visual-block"]');
    try {
      await expect(figure.getByRole("status")).toContainText("Loading");
      const reserved = await figure.locator("iframe").evaluate(el => el.getBoundingClientRect().height);
      expect(reserved).toBeGreaterThanOrEqual(120);
    } finally {
      continueFigure();
    }
    const chart = figure.frameLocator("iframe").frameLocator("iframe").locator('[role="img"]');
    await expect(chart).toHaveAccessibleName(/Work/);
    await expect(chart.locator("svg")).toContainText("Work (J)");
    await expect(editor.locator('[data-type="resource-visual-block"]')).toHaveCount(0);
    await page.reload();
    await expect(chart.locator("svg")).toContainText("Displacement (m)");
    await chart.evaluate(el => el.dispatchEvent(new Event("openclass-read-view")));
    await expect(chart).toHaveAttribute("data-oc-outline", /0, 0\s+2, 6\s+5, 15/);
    const series = chart.locator("svg text").filter({ hasText: /^Work$/ });
    const currentReading = () => chart.evaluate(el => {
      el.dispatchEvent(new Event("openclass-read-view"));
      return el.getAttribute("data-oc-outline");
    });
    for (const width of [1280, 1042, 1440]) {
      await page.setViewportSize({ width, height: 820 });
      await expect(series).toBeVisible();
      await series.click();
      await expect.poll(currentReading).not.toContain("5, 15");
      await series.click();
      await expect.poll(currentReading).toContain("5, 15");
    }
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
});

test("local Studio edits and reopens a course without any platform session or network", async ({ page, context, browser, baseURL }) => {
  const platformCalls: string[] = [];
  const errors: string[] = [];
  const api = process.env.OPENCLASS_STUDIO_E2E_API || "http://127.0.0.1:8510";
  await context.addCookies([{ name: "openclass.auth.token", value: "stale-platform-token", url: baseURL! }]);
  await context.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (!["127.0.0.1", "localhost"].includes(url.hostname)) { platformCalls.push(url.origin); return route.abort(); }
    if (/^\/api\/(?:auth|billing|account\/settings)(?:\/|$)/.test(url.pathname)) platformCalls.push(url.pathname);
    if (url.origin === api) expect(route.request().headers().authorization).toBeUndefined();
    await route.continue();
  });
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const editor = page.locator(".ProseMirror").first();
  await expect(editor).toHaveAttribute("contenteditable", "true");
  const marker = `Local course persistence ${Date.now()}`;
  const saved = page.waitForResponse(response => /\/document\/save(?:\?|$)/.test(response.url()) && response.request().method() === "POST");
  await editor.fill(marker);
  expect((await saved).ok()).toBeTruthy();
  await page.reload();
  await expect(page.locator(".ProseMirror").first()).toContainText(marker);
  const url = page.url();
  const trigger = page.getByRole("button", { name: "Export", exact: true });
  const menu = page.getByRole("menu", { name: "Export", exact: true });
  await trigger.press("Enter");
  await expect(menu.getByRole("menuitem")).toHaveText(["DOCX", "HTML", "RIDOC course package"]);
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
  for (const [label, extension] of [["DOCX", "docx"], ["HTML", "html"], ["course package", "ridoc"]]) {
    await trigger.click();
    const downloaded = page.waitForEvent("download");
    await menu.getByRole("menuitem", { name: "Export " + label, exact: true }).click();
    expect((await downloaded).suggestedFilename().toLowerCase().endsWith("." + extension)).toBe(true);
    await expect(menu).toBeHidden();
  }
  await expect(page.getByRole("button", { name: /Send message/i })).toBeDisabled();
  expect(platformCalls).toEqual([]);
  expect(errors).toEqual([]);
  const fresh = await browser.newContext();
  try {
    const reopened = await fresh.newPage();
    await reopened.goto(url);
    await expect(reopened.locator(".ProseMirror").first()).toContainText(marker);
    const bootstrap = await reopened.evaluate(async origin => (await fetch(origin + "/api/workbench/v1/bootstrap", { credentials: "include" })).json(), api);
    expect(bootstrap.principal.kind).toBe("local");
  } finally { await fresh.close(); }
  await page.screenshot({ path: test.info().outputPath("local-studio.png"), fullPage: true });
});

test("local originals keep exact bytes and a saved course reopens after its source is deleted", async ({ page, context }) => {
  const origin = process.env.OPENCLASS_STUDIO_E2E_API || "http://127.0.0.1:8510";
  await context.route("**/*", route => ["127.0.0.1", "localhost"].includes(new URL(route.request().url()).hostname) ? route.continue() : route.abort());
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const marker = `Independent saved course ${Date.now()}`;
  const saved = page.waitForResponse(response => /\/document\/save(?:\?|$)/.test(response.url()) && response.request().method() === "POST");
  await page.locator(".ProseMirror").first().fill(marker);
  expect((await saved).ok()).toBeTruthy();
  const original = "# Original heading\nExact original bytes, spacing, and source content.\n";
  const record = await page.evaluate(async ({ origin, original }) => {
    const course = await (await fetch(origin + "/api/course-package", { credentials: "include" })).json();
    const body = new FormData(); body.set("file", new File([original], "original.md", { type: "text/markdown" }));
    const response = await fetch(`${origin}/api/packages/${course.id}/sources`, { method: "POST", credentials: "include", body });
    if (!response.ok) throw new Error(await response.text());
    return { packageId: course.id, source: await response.json() };
  }, { origin, original });
  expect(record.source.metadata.source_backend).toBe("local");
  await expect.poll(async () => page.evaluate(async ({ origin, record }) => {
    const rows = await (await fetch(`${origin}/api/packages/${record.packageId}/sources`, { credentials: "include" })).json();
    return rows.find((row: { id: string }) => row.id === record.source.id)?.metadata?.basic_read_status;
  }, { origin, record })).toBe("ready");
  const downloaded = await page.evaluate(async ({ origin, record }) => {
    const response = await fetch(`${origin}/api/packages/${record.packageId}/sources/${record.source.id}/download`, { credentials: "include" });
    if (!response.ok) throw new Error(await response.text());
    return response.text();
  }, { origin, record });
  expect(downloaded).toBe(original);
  expect(await page.evaluate(async ({ origin, record }) => (await fetch(`${origin}/api/packages/${record.packageId}/sources/${record.source.id}`, { method: "DELETE", credentials: "include" })).status, { origin, record })).toBe(200);
  await page.reload();
  await expect(page.locator(".ProseMirror").first()).toContainText(marker);
});

test("an unfinished formula stays editable after an offline save and reload", async ({ page, context }) => {
  await context.route("**/*", route =>
    ["127.0.0.1", "localhost"].includes(new URL(route.request().url()).hostname) ? route.continue() : route.abort());
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const editor = page.locator(".ProseMirror").first();
  const saved = page.waitForResponse(response =>
    response.request().method() === "POST" && /\/document\/save(?:\?|$)/.test(response.url()));
  await editor.fill("Ratio \\(2:5\\) at 12:30.");
  expect((await saved).ok()).toBeTruthy();
  await expect(editor.locator('[data-latex="2:5"] .katex')).toBeVisible();
  const nextSave = page.waitForResponse(response =>
    response.request().method() === "POST" && /\/document\/save(?:\?|$)/.test(response.url()));
  await editor.fill("Ratio \\(2:5\\) at 12:30. Draft $x+");
  expect((await nextSave).ok()).toBeTruthy();
  await page.reload();
  await expect(editor.locator('[data-latex="2:5"] .katex')).toBeVisible();
  await expect(editor).toContainText("Draft $x+");
  await expect(editor).toHaveAttribute("contenteditable", "true");
  await expect(page.getByTestId("board-validation-issues")).toHaveCount(0);
});

test("a portable RIDOC renders its embedded image and equation without the author's profile", async ({ page, context }) => {
  const root = path.resolve(__dirname, "../../..");
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "studio-portable-browser-"));
  try {
    const fixture = path.join(directory, "portable.ridoc");
    execFileSync(path.join(root, ".venv/bin/python"), [path.join(root, "apps/api/tests/test_studio_portable.py"), path.join(directory, "author"), fixture], { cwd: root, timeout: 60_000 });
    fs.rmSync(path.join(directory, "author"), { recursive: true });
    await context.route("**/*", route => ["127.0.0.1", "localhost"].includes(new URL(route.request().url()).hostname) ? route.continue() : route.abort());
    await page.goto("/studio");
    await openLocalCourses(page);
    await page.getByLabel("Import RIDOC file").setInputFiles(fixture);
    await expect(page.locator(".ProseMirror").first()).toContainText("Portable course fixture");
    const image = page.locator('.ProseMirror img[alt="Portable image"]').first();
    await expect(image).toBeVisible();
    await expect.poll(() => image.evaluate(element => (element as HTMLImageElement).naturalWidth)).toBe(1);
    await image.press("Enter");
    const modal = page.locator("dialog.oc-board-image-preview");
    await expect(modal).toBeVisible();
    await expect(modal).toContainText("Portable image");
    await page.keyboard.press("Escape");
    await expect(modal).toHaveCount(0);
    const editor = page.locator(".ProseMirror").first();
    await expect(editor.locator(".katex")).toHaveCount(2);
    const roman = editor.locator('[data-type="block-math"]').filter({ has: page.locator(".katex") });
    await expect(roman).toHaveAttribute("data-latex", /Fe\(OH\)_3\\downarrow/);
    // Keep the saved conversation taller than the chat pane when reopening.
    await page.setViewportSize({ width: 1280, height: 520 });
    const chat = page.locator("[data-chat-scroll-area]");
    await chat.evaluate(area => { area.scrollTop = area.scrollHeight; });
    expect(await chat.evaluate(area => area.scrollTop)).toBeGreaterThan(0);
    await page.reload();
    await expect(roman).toHaveAttribute("data-latex", /Fe\(OH\)_3\\downarrow/);
    await expect(chat.getByText("Complete fixture question", { exact: true })).toBeInViewport();
    expect(await chat.evaluate(area => area.scrollTop)).toBe(0);
    await expect.poll(() => page.locator('.ProseMirror img[alt="Portable image"]').first().evaluate(element => (element as HTMLImageElement).naturalWidth)).toBe(1);
    const reply = chat.getByRole("group", { name: "Reply actions", exact: true }).first();
    const fork = reply.getByRole("button", { name: "Fork from here" });
    await expect(fork).toBeVisible();
    await reply.getByRole("button", { name: "More actions" }).click();
    await expect(reply.getByRole("menuitem", { name: "Fork from here" })).toHaveCount(0);
    await page.keyboard.press("Escape");
    await fork.press("Enter");
    await expect(page.getByTestId("historical-fork-banner")).toBeVisible();
  } finally { fs.rmSync(directory, { recursive: true, force: true }); }
});

test("the avatar keeps sign in and local controls in a compact account menu", async ({ page, context }) => {
  await context.route("**/*", route => ["127.0.0.1", "localhost"].includes(new URL(route.request().url()).hostname) ? route.continue() : route.abort());
  await context.route("**/api/workbench/v1/platform/connect", route => route.fulfill({ status: 503, json: { detail: "Official sign-in is unavailable in this offline test." } }));
  const panelNavigations: string[] = [];
  page.on("request", request => {
    const url = new URL(request.url());
    if (url.pathname === "/studio" && url.searchParams.has("platform")) panelNavigations.push(request.url());
  });
  await page.goto("/studio");
  const avatar = page.getByRole("button", { name: "OpenClass User Avatar", exact: true });
  await expect(avatar).toBeVisible();
  const avatarBounds = await avatar.boundingBox();
  expect(avatarBounds?.width).toBe(44);
  await expect(page.getByRole("button", { name: "OpenClass connection", exact: true })).toHaveCount(0);
  await avatar.click();
  await expect(page.getByRole("menuitem", { name: "Sign in to OpenClass", exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await expect(avatar).toBeFocused();
  await avatar.click();
  await page.getByRole("menuitem", { name: "Model settings", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Personal models", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Close dialog", exact: true }).click();
  await avatar.click();
  await page.getByRole("menuitem", { name: "Sign in to OpenClass", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "OpenClass connection", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Connect OpenClass account", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Close platform connection", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "OpenClass connection", exact: true })).toHaveCount(0);
  await avatar.click();
  await expect(page.getByRole("menu", { name: "Account menu", exact: true })).toBeVisible();
  expect(panelNavigations).toEqual([]);
  await page.screenshot({ path: test.info().outputPath("avatar-restored.png"), fullPage: true });
});

test("sign in opens official authorization and shows the approved account and credits after refresh", async ({ page, context }) => {
  let connected = false;
  let started = 0;
  let disconnected = 0;
  await context.route("**/api/workbench/v1/platform", route => {
    if (route.request().method() === "DELETE") {
      connected = false; disconnected += 1;
      return route.fulfill({ json: { connected: false, remote_revoked: true } });
    }
    return route.fulfill({ json: { connected, origin: "https://open-classes.com", ...(connected ? {
      account_id: "approved-account", email: "approved@example.test", scopes: ["models.invoke"],
      wallet: { balance_credits: 50, available_credits: 45, reserved_credits: 5 },
    } : {}) } });
  });
  await context.route("**/api/workbench/v1/platform/connect", route => {
    expect(route.request().postDataJSON()).toEqual({ scopes: ["models.invoke"] });
    started += 1;
    return route.fulfill({ json: { attempt_id: "test-attempt", user_code: "ABCD-EFGH", interval: 0.05, expires_in: 600,
      verification_uri_complete: "https://open-classes.com/studio-connect?user_code=ABCD-EFGH" } });
  });
  await context.route("**/api/workbench/v1/platform/connect/test-attempt", route => {
    connected = true;
    return route.fulfill({ json: { status: "connected" } });
  });
  await context.route("https://open-classes.com/studio-connect?user_code=ABCD-EFGH", route => route.fulfill({ body: "<h1>Official device authorization fixture</h1>", contentType: "text/html" }));
  await page.goto("/studio");
  await page.getByRole("button", { name: "OpenClass User Avatar", exact: true }).click();
  const popup = page.waitForEvent("popup");
  await page.getByRole("menuitem", { name: "Sign in to OpenClass", exact: true }).click();
  const official = await popup;
  await expect(official).toHaveURL("https://open-classes.com/studio-connect?user_code=ABCD-EFGH");
  const dialog = page.getByRole("dialog", { name: "OpenClass connection", exact: true });
  await expect(dialog).toContainText("approved@example.test");
  await expect(dialog).toContainText("Available credits: 45");
  expect(started).toBe(1);
  await page.getByRole("button", { name: "Close platform connection", exact: true }).click();
  await page.reload();
  await page.getByRole("button", { name: "OpenClass User Avatar", exact: true }).click();
  await page.getByRole("menuitem", { name: "OpenClass account", exact: true }).click();
  await expect(dialog).toContainText("approved@example.test");
  expect(started).toBe(1);
  await page.getByRole("button", { name: "Disconnect platform", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Disconnected");
  expect(disconnected).toBe(1);
  await page.getByRole("button", { name: "Close platform connection", exact: true }).click();
  await expect(page.locator(".ProseMirror").first()).toHaveAttribute("contenteditable", "true");
  await official.close();
});

test("a sign-in failure keeps the local editor available and does not show a connected account", async ({ page, context }) => {
  await context.route("**/api/workbench/v1/platform", route => route.fulfill({ json: { connected: false, origin: "https://open-classes.com" } }));
  await context.route("**/api/workbench/v1/platform/connect", route => route.fulfill({ status: 503, json: { detail: "Official sign-in is temporarily unavailable." } }));
  await page.goto("/studio");
  await page.getByRole("button", { name: "OpenClass User Avatar", exact: true }).click();
  await page.getByRole("menuitem", { name: "Sign in to OpenClass", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("temporarily unavailable");
  await expect(page.getByRole("button", { name: "Connect OpenClass account", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "Close platform connection", exact: true }).click();
  await expect(page.locator(".ProseMirror").first()).toHaveAttribute("contenteditable", "true");
});

async function importTestLesson(page: Page, fixture: string, lessonId: string) {
  await openLocalCourses(page);
  const opened = page.waitForResponse((response) => {
    const url = new URL(response.url());
    return response.request().method() === "GET" && url.pathname === "/api/course-package"
      && url.searchParams.get("lesson_id") === lessonId && response.ok();
  });
  await page.getByLabel("Import RIDOC file").setInputFiles(fixture);
  await (await opened).finished();
}

test("a portable 3.7 course displays interactive readings and retains them after editing", async ({ page, context, baseURL }) => {
  const root = path.resolve(__dirname, "../../..");
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "studio-interactive-browser-"));
  try {
    const platformFixture = process.env.OPENCLASS_STUDIO_INTERACTIVE_FIXTURE;
    const fixture = platformFixture || path.join(directory, "chart.ridoc");
    const marker = platformFixture ? "Compare both regions." : "Read the chart in " + path.basename(directory) + ".";
    const python = path.join(root, ".venv/bin/python");
    const fixtureArgs = platformFixture
      ? ["-c", [
        "from pathlib import Path",
        "import sys",
        "from openclass_core.services.ridoc_v3 import read_ridoc_v3",
        "print(read_ridoc_v3(Path(sys.argv[1])).package.lesson_order[0])",
      ].join("\n"), fixture]
      : [path.join(root, "apps/api/tests/test_studio_interactive_course.py"), path.join(directory, "author"), fixture, marker];
    const lessonId = execFileSync(python, fixtureArgs, { cwd: root, encoding: "utf8", timeout: 60_000 }).trim();
    const external: string[] = [];
    await context.route("**/*", (route) => {
      const url = new URL(route.request().url());
      if (["127.0.0.1", "localhost"].includes(url.hostname)) return route.continue();
      external.push(url.origin);
      return route.abort();
    });
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: baseURL });
    await page.goto("/studio");
    await importTestLesson(page, fixture, lessonId);
    const board = page.locator('.ProseMirror[contenteditable="true"]').filter({ hasText: marker });

    const visual = board.locator('[data-type="interactive-visual-block"]');
    await expect(visual).toHaveAttribute("data-visual-ready", "true");
    const frame = visual.frameLocator("iframe").frameLocator("iframe");
    await expect(frame.getByText("North: 12 kWh")).toBeVisible();
    await frame.getByRole("button", { name: "Select South" }).click();
    await expect(frame.getByText("South: 27 kWh")).toBeVisible();
    await visual.getByRole("button", { name: "Copy reading" }).click();
    await expect(visual.getByRole("status")).toHaveText("Reading copied.");
    expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("South: 27 kWh");

    const paragraph = board.locator(":scope > p").first();
    await paragraph.click();
    // End can leave the caret before the final period on macOS.
    await paragraph.evaluate(el => window.getSelection()!.collapse(el, el.childNodes.length));
    const saved = page.waitForResponse((response) => /\/document\/save(?:\?|$)/.test(response.url()) && response.request().method() === "POST");
    await page.keyboard.insertText(" Checked locally.");
    expect((await saved).ok()).toBeTruthy();
    await page.reload();
    await expect(paragraph).toContainText(marker + " Checked locally.");
    await expect(visual).toHaveAttribute("data-visual-ready", "true");
    await expect(frame.getByText("North: 12 kWh")).toBeVisible();
    await expect(page.getByRole("group", { name: "Reply actions" }).first()).toBeVisible();
    expect(external).toEqual([]);
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

test("selected equations open interactive plots with the local renderer", async ({ page, context }) => {
  const root = path.resolve(__dirname, "../../..");
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "studio-formula-browser-"));
  try {
    const fixture = path.join(directory, "formulas.ridoc");
    const marker = "Plot the equations in " + path.basename(directory) + ".";
    const lessonId = execFileSync(path.join(root, ".venv/bin/python"), [
      path.join(root, "apps/api/tests/test_studio_interactive_course.py"),
      path.join(directory, "author"),
      fixture,
      marker,
    ], { cwd: root, encoding: "utf8", timeout: 60_000 }).trim();
    const external: string[] = [];
    await context.route("**/*", (route) => {
      const url = new URL(route.request().url());
      if (["127.0.0.1", "localhost"].includes(url.hostname)) return route.continue();
      external.push(url.origin);
      return route.abort();
    });
    await page.goto("/studio");
    await importTestLesson(page, fixture, lessonId);
    const board = page.locator('.ProseMirror[contenteditable="true"]').filter({ hasText: marker });
    await expect(board).toBeVisible();
    const equations = board.locator(':scope > [data-type="block-math"]');
    await expect(equations).toHaveCount(2);
    const plotButton = page.getByRole("button", { name: "Plot formula" });
    for (const [index, title] of ["y =", "z =", "y ="].entries()) {
      await equations.nth(index % 2).click();
      await expect(plotButton).toBeEnabled();
      if (index === 1) {
        // Wait for focus and the new equation's selection to settle. The plot command
        // can still be enabled from the previous equation while a click is being applied.
        await expect(board).toBeFocused();
        await expect(equations.nth(index)).toHaveClass(/ProseMirror-selectednode/);
        await board.evaluate(async element => {
          await new Promise<void>(painted => requestAnimationFrame(() => requestAnimationFrame(() => painted())));
          const text = element.querySelector(":scope > p")?.firstChild;
          const selection = element.ownerDocument.getSelection();
          if (!text || !selection) throw new Error("Missing introductory paragraph or native selection");
          selection.collapse(text, 0);
        });
        await expect(board.locator(".ProseMirror-selectednode")).toHaveCount(0);
        expect(await board.evaluate(element => {
          const selection = element.ownerDocument.getSelection();
          return selection?.isCollapsed && selection.anchorOffset === 0 &&
            selection.anchorNode === element.querySelector(":scope > p")?.firstChild;
        })).toBe(true);
        await expect(plotButton).toBeEnabled();
      }
      if (index === 2) await plotButton.press("Enter");
      else await plotButton.click({ timeout: 15_000 });
      const preview = page.getByRole("dialog", { name: "Formula plot" });
      await expect(preview).toBeVisible();
      const plot = preview.frameLocator("iframe");
      await expect(plot.locator("#oc-function-plot canvas")).toBeVisible();
      await expect(plot.locator("#oc-title")).toContainText(title);
      await preview.getByRole("button", { name: "Close plot" }).click();
      await expect(preview).toHaveCount(0);
      await expect(plotButton).toBeFocused();
    }
    await board.getByText(marker, { exact: true }).click();
    await expect(plotButton).toBeDisabled();
    expect(external).toEqual([]);
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

test("the hosted measurement course recalculates offline and preserves the formatted note", async ({ page, context }) => {
  await context.route("**/*", route => {
    const host = new URL(route.request().url()).hostname;
    return ["127.0.0.1", "localhost"].includes(host) ? route.continue() : route.abort();
  });
  await page.goto("/studio");
  await openLocalCourses(page);
  await page.getByLabel("Import RIDOC file").setInputFiles(path.resolve(__dirname, "../../../apps/api/tests/fixtures/bound-measurements.ridoc"));
  const editor = page.locator(".ProseMirror").first();
  const figure = editor.locator('[data-type="interactive-visual-block"]');
  const visible = figure.frameLocator("iframe").frameLocator("iframe");
  await expect(visible.getByText("April 46 m/s", { exact: true })).toBeVisible();
  const saved = page.waitForResponse(r => /\/document\/save(?:\?|$)/.test(r.url()) && r.request().method() === "POST");
  await editor.getByRole("cell", {name:"46", exact:true}).locator("p").fill("49");
  expect((await saved).ok()).toBeTruthy();
  await expect(visible.getByText("April 49 m/s", { exact: true })).toBeVisible();
  await page.reload();
  await expect(visible.getByText("April 49 m/s", { exact: true })).toBeVisible();
  const note = editor.getByText("Calibrated observation.", {exact:true});
  await expect(note).toHaveCSS("font-size", "24px");
  await expect(note.locator("xpath=ancestor::p[1]")).toHaveCSS("text-align", "right");
  const api = process.env.OPENCLASS_STUDIO_E2E_API || "http://127.0.0.1:8510";
  const course = await (await page.request.get(api + "/api/course-package")).json();
  const lesson = course.active_lesson_id;
  const historyUrl = api + "/api/lessons/" + lesson + "/history/nodes";
  const before = await (await page.request.get(historyUrl + "?scope=all")).json();
  let previous = "";
  for (const node of before.nodes) {
    if (node.kind !== "C" || node.initial) continue;
    const {document} = await (await page.request.get(historyUrl + "/" + node.id + "/document")).json();
    if (document.content_json.content[0]?.content?.[2]?.content?.[1]?.content?.[0]?.content?.[0]?.text === "46") {
      previous = node.id;
      break;
    }
  }
  expect(previous).toBeTruthy();
  const historyButton = page.getByRole("button", {name:"History", exact:true});
  if (!await historyButton.isVisible()) await page.getByRole("button", {name:/Expand right sidebar|Expand right column/}).first().click();
  await historyButton.click();
  const previousRow = page.locator('[data-history-node-id="' + previous + '"]').first();
  await previousRow.getByRole("button", {name: "More actions"}).click();
  await previousRow.getByRole("button", {name:"Preview", exact:true}).click();
  await expect(visible.getByText("April 46 m/s", {exact:true})).toBeVisible();
  await figure.getByRole("button", {name:"Reference", exact:true}).click();
  await page.locator("[data-selection-popover]").getByRole("button", {name:"Reference to input box", exact:true}).click();
  await expect(page.getByRole("button", {name:"Remove reference 1", exact:true})).toBeVisible();
  expect((await (await page.request.get(historyUrl + "?scope=all")).json()).ridoc_revision).toBe(before.ridoc_revision);
});

test("reviewed OpenUI records follow a native edit offline and after reopening", async ({ page, context }) => {
  const external: string[] = [];
  await context.route(/^https?:\/\//, route => {
    const url = new URL(route.request().url());
    if (["127.0.0.1", "localhost"].includes(url.hostname)) return route.continue();
    external.push(url.hostname);
    return route.abort();
  });
  await page.goto("/studio");
  await openLocalCourses(page);
  const fixture = process.env.OPENCLASS_STUDIO_RECORD_FIXTURE || path.resolve(__dirname, "../../../apps/api/tests/fixtures/bound-records.ridoc");
  await page.getByLabel("Import RIDOC file").setInputFiles(fixture);
  const editor = page.locator(".ProseMirror").first();
  const view = editor.locator('[data-type="interactive-visual-block"]').frameLocator("iframe").frameLocator("iframe").locator("body");
  await expect(view).toContainText(/West\s*12/);
  const figure = editor.locator('[data-type="interactive-visual-block"]');
  const toolbar = figure.locator(":scope > div").first();
  for (const name of ["Reference", "Expand", "Copy reading"]) {
    const control = toolbar.getByRole("button", { name, exact: true });
    await expect(control).toHaveText("");
    await expect(control.locator("svg[aria-hidden=true]")).toBeVisible();
    await expect(control).toHaveAttribute("title", name);
  }
  await toolbar.getByRole("button", {name:"Reference", exact:true}).click();
  await expect(page.getByRole("button", {name:"Reference to input box", exact:true})).toBeVisible();
  await expect(toolbar.locator("strong")).toBeHidden();
  await expect(figure.locator(".oc-figure-description")).toBeHidden();
  await expect(figure).toHaveCSS("border-top-width", "0px");
  await toolbar.getByRole("button", {name:"Expand", exact:true}).click();
  await expect(toolbar.locator("strong")).toBeVisible();
  await expect(figure).toHaveClass(/is-expanded/);
  await toolbar.getByRole("button", {name:"Collapse", exact:true}).press("Escape");
  await expect(toolbar.getByRole("button", {name:"Expand", exact:true})).toBeFocused();
  const saved = page.waitForResponse(r => /\/document\/save(?:\?|$)/.test(r.url()) && r.request().method() === "POST");
  await editor.getByRole("cell", {name: "12", exact: true}).locator("p").fill("19");
  expect((await saved).ok()).toBeTruthy();
  await expect(view).toContainText(/West\s*19/);
  await page.reload();
  await expect(view).toContainText(/West\s*19/);
  await expect(view).toContainText(/North\s*13/);
  await expect(editor.getByText("Calibrated observation.", {exact: true})).toHaveCSS("font-size", "24px");
  expect(external).toEqual([]);
});

test("saved chat renders plain fractions and signed variables without marking code or dates", async ({ page }) => {
  await page.setContent(markdownToChatHtml("f(x)=1/(x-1)\n\nA signed variable \\(-t\\).\n\n2026/10/21 and \x60f(x)=1/x\x60"));
  await expect(page.locator(".katex-display")).toHaveCount(1);
  await expect(page.locator(".katex")).toHaveCount(2);
  await expect(page.locator(".mfrac").first()).toBeVisible();
  await expect(page.locator("code")).toHaveText("f(x)=1/x");
});

test("local Studio recalculates cross-table data and confirms individual reviews offline", async ({page,context}) => {
  await context.route(/^https?:\/\//,route=>["127.0.0.1","localhost"].includes(new URL(route.request().url()).hostname)?route.continue():route.abort());
  await page.goto("/studio");
  const fixture = process.env.OPENCLASS_STUDIO_COMPLEX_FIXTURE || path.resolve(__dirname, "../../../apps/api/tests/fixtures/complex-data.ridoc");
  const root = path.resolve(__dirname, "../../..");
  const lessonId = execFileSync(path.join(root,".venv/bin/python"),["-c","import json,sys,zipfile; print(json.loads(zipfile.ZipFile(sys.argv[1]).read('package.json'))['lesson_order'][0])",fixture],{encoding:"utf8"}).trim();
  let checkStarted!: () => void;
  let releaseCheck!: () => void;
  const checking = new Promise<void>(resolve => { checkStarted = resolve; });
  const slowRecovery = new Promise<void>(resolve => { releaseCheck = resolve; });
  await context.route(`**/api/lessons/${lessonId}/history/edit-session`, async route => {
    if (route.request().method() === "GET") {
      checkStarted();
      await slowRecovery;
    }
    await route.continue().catch(() => {});
  });
  const editor = page.locator(".ProseMirror").filter({hasText:"Check the combined April reading against both source tables."}).first();
  const source = editor.getByRole("table").first();
  const calc = editor.getByRole("table").nth(2);
  try {
    await importTestLesson(page,fixture,lessonId);
    await checking;
    await expect(editor).toHaveAttribute("contenteditable", "true", { timeout: 5000 });
    const saved = page.waitForResponse(res => res.request().method() === "POST" && res.url().includes("/document/save"));
    await source.getByRole("cell",{name:"12",exact:true}).locator("p").fill("15");
    expect((await saved).ok()).toBeTruthy();
  } finally {
    releaseCheck();
  }
  await expect(calc.getByRole("cell",{name:"19",exact:true})).toBeVisible();
  await expect(calc.getByRole("cell",{name:"34",exact:true})).toBeVisible();
  const panels = editor.locator("details.oc-data-review");
  await expect(panels).toHaveCount(2);
  const quiz=panels.filter({hasText:"Choose the combined April reading."});
  // Wait for the two sandboxed views to finish measuring before using
  // the review controls immediately below them.
  for (const figure of await editor.locator('[data-type="interactive-visual-block"]').all()) {
    await figure.scrollIntoViewIfNeeded();
    await expect(figure).toHaveAttribute("data-visual-ready", "true");
  }
  await quiz.locator("summary").click();
  await expect(quiz).toContainText("Question 1");
  await expect(quiz).not.toContainText("Choose the March flow.");
  await expect(quiz).toContainText("19");
  const confirmed=page.waitForResponse(res => res.request().method()==="POST" && res.url().includes("/document/save"));
  await quiz.getByRole("button",{name:/Mark reviewed/}).click();
  expect((await confirmed).ok()).toBeTruthy();
  await expect(panels).toHaveCount(1);
  await page.reload();
  await expect(calc.getByRole("cell",{name:"34",exact:true})).toBeVisible();
  await expect(panels).toHaveCount(1);
  const note=panels.filter({hasText:"Check the combined April reading"});
  await note.locator("summary").click();
  const savedNote=page.waitForResponse(res => res.request().method()==="POST" && res.url().includes("/document/save"));
  await note.getByRole("button",{name:/Mark reviewed/}).click();
  expect((await savedNote).ok()).toBeTruthy();
  await expect(panels).toHaveCount(0);
});

test("local learning record continues in a new review course offline", async ({page,context})=>{
  await context.route(/^https?:\/\//,route=>["localhost","127.0.0.1"].includes(new URL(route.request().url()).hostname)?route.continue():route.abort());
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const saved = page.waitForResponse(r => /\/document\/save(?:\?|$)/.test(r.url()) && r.request().method() === "POST");
  await page.locator(".ProseMirror").first().fill("Independent measurements reduce random scatter. A fixed offset remains.");
  const saveResponse = await saved;
  expect(saveResponse.ok()).toBeTruthy();
  await expect(page.getByRole("button",{name:"Learning & review",exact:true,includeHidden:true})).toHaveCount(0);
  const lessonId = new URL(saveResponse.url()).pathname.split("/").at(-3)!;
  const goalTitle = "Interpret measurements independently " + lessonId;
  await page.goto("/studio?" + new URLSearchParams({lesson:lessonId,study:lessonId}));
  const panel=page.getByRole("dialog",{name:"Learning & review"});
  const addGoal = panel.locator("details").filter({has:page.locator("summary", {hasText:"Add a learning goal"})});
  await expect(addGoal.locator("summary").first()).toBeVisible();
  if (await addGoal.getAttribute("open") === null) await addGoal.locator("summary").first().click();
  const source=panel.getByLabel("Course passage or question");
  await expect.poll(()=>source.locator("option").count()).toBeGreaterThan(1);
  await source.selectOption({index:1});
  await panel.getByLabel("What do you want to be able to do?").fill(goalTitle);
  await panel.getByRole("button",{name:"Save goal",exact:true}).click();
  await panel.getByRole("button",{name:"Recall this passage"}).click();
  await panel.getByLabel("Your answer").fill("A new response from this local profile.");
  await panel.getByRole("button",{name:"Submit my answer"}).click();
  await panel.getByLabel("Your assessment").selectOption("partial");
  await panel.getByLabel("Reason",{exact:true}).fill("Missed a unit conversion.");
  await panel.getByRole("button",{name:"Save assessment"}).click();
  await expect(panel.getByText(/Needs practice · Assessed attempts 1/)).toBeVisible();
  await panel.getByRole("button",{name:"Review",exact:true}).click();
  await panel.getByRole("checkbox",{name:goalTitle,exact:true}).check();
  await panel.getByRole("button",{name:"Create review course",exact:true}).click();
  const [next]=await Promise.all([context.waitForEvent("page"),panel.getByRole("link",{name:/Open the review course/}).click()]);
  await expect(next.getByRole("dialog",{name:"Learning & review"}).getByText(/Needs practice · Assessed attempts 1/)).toBeVisible();
});

test("a saved concept diagram changes its system boundary and reopens in its initial state", async ({ page, context }) => {
  const root = path.resolve(__dirname, "../../..");
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "studio-concept-scene-"));
  try {
    const fixture = process.env.OPENCLASS_STUDIO_CONCEPT_FIXTURE || path.join(folder, "scene.ridoc");
    if (!process.env.OPENCLASS_STUDIO_CONCEPT_FIXTURE) {
      execFileSync(path.join(root, ".venv/bin/python"),
        [path.join(root, "apps/api/tests/test_concept_course_replay.py"), fixture],
        { cwd: root, env: { ...process.env, PYTHONPATH: path.join(root, "apps/api") } });
    }
    await context.route(/^https?:\/\//, route =>
      ["127.0.0.1", "localhost"].includes(new URL(route.request().url()).hostname) ? route.continue() : route.abort());
    await page.goto("/studio");
    await openLocalCourses(page);
    await page.getByLabel("Import RIDOC file").setInputFiles(fixture);
    const block = page.locator('.ProseMirror [data-type="interactive-visual-block"]').first();
    const scene = block.frameLocator("iframe").first().frameLocator("iframe").first().frameLocator("iframe").first();
    const firstCaption = scene.locator("figcaption").filter({ hasText: "乙对甲的作用是外力。" });
    const selected = scene.getByRole("radio", { name: "只选甲" });
    await expect(selected).toBeChecked();
    await scene.locator('label[for="v1"]').click();
    await expect(scene.getByRole("radio", { name: "同时选甲乙" })).toBeChecked();
    await expect(scene.locator("figcaption").filter({ hasText: "两个相互作用均为内力。" })).toBeVisible();
    await expect(scene.locator("figure:visible svg rect[stroke-dasharray]")).toHaveCount(1);
    await expect(firstCaption).toBeHidden();
    await page.reload();
    await expect(selected).toBeChecked();
    await expect(firstCaption).toBeVisible();
    await expect(scene.locator("figure:visible figcaption")).toContainText("乙对甲的作用是外力");
    await selected.focus();
    await selected.press("ArrowRight");
    await expect(scene.getByRole("radio", { name: "同时选甲乙" })).toBeChecked();
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
});

test("authored lectures are headings and student follow-ups stay paired after reopen", async ({ page }) => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "openclass-lecture-"));
  const root = path.resolve(__dirname, "../../..");
  try {
    execFileSync(path.join(root, ".venv/bin/python"),
      [path.join(__dirname, "authored_lesson.py"), folder],
      { cwd: root, env: { ...process.env, PYTHONPATH: path.join(root, "apps/api") } });
    const file = path.join(folder, "lesson.ridoc");
    await page.goto("/studio");
    await openLocalCourses(page);
    await page.getByLabel("Import RIDOC file").setInputFiles(file);
    for (const reopen of [false, true]) {
      if (reopen) await page.reload();
      await expect(page.locator("[data-reply-edit]")).toHaveCount(1);
      await expect(page.locator(".ProseMirror .katex").first()).toBeVisible();
      const lecture = page.locator('[data-authored-prompt="lecture"]');
      await expect(lecture).toHaveText("01 · Reading a rate");
      await expect(lecture).toHaveAttribute("role", "heading");
      await expect(page.locator('[data-authored-prompt="followup"]')).toContainText("Student follow-up");
      await expect(page.locator('[data-authored-prompt="summary"]')).toHaveText("Lesson recap");
      await expect(page.locator("[data-authored-prompt]")).toHaveCount(3);
      const text = await page.locator("body").innerText();
      const order = ["01 · Reading a rate", "A rate compares two quantities.", "Can the time interval be zero?",
        "Division by zero is undefined.", "Lesson recap", "Always check the units and the interval.", "02 · Original user text"];
      let position = -1;
      for (const phrase of order) {
        const start = text.indexOf(phrase, position + 1);
        expect(start, phrase).toBeGreaterThan(position);
        position = start;
      }
    }
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
});

test("a lost local upload response reopens the same source receipt", async ({ page }) => {
  const origin = process.env.OPENCLASS_STUDIO_E2E_API || "http://127.0.0.1:8510";
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const result = await page.evaluate(async origin => {
    const course = await (await fetch(origin + "/api/course-package", { credentials: "include" })).json();
    const path = origin + "/api/packages/" + course.id;
    const id = crypto.randomUUID();
    const options = { credentials: "include" as const };
    const form = new FormData();
    form.append("file", new File(["sample " + id], "receipt.txt", { type: "text/plain" }));
    form.append("request_id", id);
    const post = async () => {
      const response = await fetch(path + "/sources", { ...options, method: "POST", body: form });
      if (!response.ok) throw new Error("Upload failed " + response.status);
      return response.json();
    };
    const first = await post();
    const lookup = await (await fetch(path + "/source-imports/" + id, options)).json();
    const again = await post();
    const rows = await (await fetch(path + "/sources", options)).json();
    return { first: first.source_id, lookup: lookup.source?.id, again: again.source_id,
      count: rows.filter((row: { id: string }) => row.id === first.source_id).length };
  }, origin);
  expect(result.first).toBeTruthy();
  expect(result).toEqual({ first: result.first, again: result.first, lookup: result.first, count: 1 });
});

test("course layout fits automatically, keeps explicit sizes and restores both on request", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const handle = page.getByRole("separator", { name: "Adjust Chatbot width" });
  const auto = page.getByRole("button", { name: /^(Auto fit|Manual)$/ });
  const board = page.locator("[data-board-scroll-container]");
  const zoom = page.getByRole("slider", { name: "Page zoom" });
  const width = () => handle.evaluate(el => Number(el.getAttribute("aria-valuenow")));
  await expect(auto).toHaveAttribute("aria-pressed", "true");
  const wide = await width();
  const fitted = async () => {
    await expect.poll(() => board.evaluate(el => {
      const sheet = el.querySelector(".word-editor__page")!;
      return Math.abs(el.clientWidth - 24 - sheet.getBoundingClientRect().width) < 1 && el.scrollWidth <= el.clientWidth + 1;
    })).toBe(true);
    return board.locator(".word-editor__page").first().evaluate(el => el.getBoundingClientRect().width / (el as HTMLElement).offsetWidth);
  };
  const initial = await fitted();
  expect(initial).toBeGreaterThan(1);
  await page.setViewportSize({ width: 1042, height: 706 });
  await expect.poll(width).toBeLessThan(wide);
  const small = await fitted();
  expect(small).toBeLessThan(1);
  const before = await width();
  const scale = () => board.locator(".word-editor__page").first().evaluate(el =>
    el.getBoundingClientRect().width / (el as HTMLElement).offsetWidth);
  await auto.click();
  await expect(auto).toHaveText("Manual");
  expect(await width()).toBe(before);
  await handle.press("ArrowRight");
  await expect(auto).toHaveAttribute("aria-pressed", "false");
  await expect.poll(scale).toBeCloseTo(small, 4);
  expect(await board.evaluate(el => el.scrollWidth - el.clientWidth)).toBe(24);
  expect(await width()).toBe(before + 24);
  await zoom.press("ArrowRight");
  await expect.poll(scale).toBeGreaterThan(small);
  const chosen = await scale();
  expect(await width()).toBe(before + 24);
  const ratio = await width() / 1042;
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.reload();
  await expect(handle).toHaveAttribute("aria-valuenow", String(Math.round(1440 * ratio)));
  await expect.poll(scale).toBeCloseTo(chosen, 4);
  await auto.press("Enter");
  await expect(auto).toHaveAttribute("aria-pressed", "true");
  expect(await fitted()).toBe(initial);
  expect(await width()).toBe(wide);
  await page.reload();
  await expect(auto).toHaveAttribute("aria-pressed", "true");
});

test("inspect a course premise after importing and reopening its RIDOC", async ({ page }) => {
  await page.goto("/studio");
  await openLocalCourses(page);
  await page.getByLabel("Import RIDOC file").setInputFiles(path.resolve(__dirname, "../../../apps/api/tests/fixtures/course-context.ridoc"));
  const details = page.locator("details").filter({ has: page.locator("summary").filter({ hasText: "Course references (" }) });
  await expect(details).toBeVisible();
  await details.locator("summary").focus();
  await page.keyboard.press("Enter");
  await expect(details).toContainText("Δp = 17 Pa");
  await expect(details).toContainText("Premise");
  await page.reload();
  await details.locator("summary").click();
  await expect(details).toContainText("Δp = 17 Pa");
});


test("a saved history quote keeps its own line beside the reference controls", async ({ page }) => {
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const saved = page.waitForResponse(response => response.url().includes("/document/save") &&
    response.request().method() === "POST");
  await page.locator(".ProseMirror").first().fill("Visible history quote");
  expect((await saved).ok()).toBeTruthy();
  const expand = page.getByRole("button", { name: /Expand right sidebar|Expand right column/ });
  if (await expand.isVisible()) await expand.click();
  await page.getByRole("button", { name: "History", exact: true }).click();
  const row = page.locator("[data-history-node-id]").filter({ hasText: "Document edit" });
  await expect(row).toBeVisible();
  for (const width of [320, 1042, 1440]) {
    await page.setViewportSize({ width, height: 860 });
    const graph = page.getByTestId("history-graph-viewport");
    await expect(graph).toBeVisible();
    // Scroll before opening the popover. Scrolling the panel dismisses it.
    await row.scrollIntoViewIfNeeded();
    await row.getByRole("button", {name: "More actions"}).click();
    if (width === 320) {
      await expect(graph.getByRole("columnheader")).toHaveCount(3);
      await expect(row.getByRole("cell")).toHaveCount(3);
      await page.screenshot({ path: test.info().outputPath("local-history-narrow.png") });
      await expect(row.getByRole("button", { name: "Preview", exact: true })).toBeInViewport({ ratio: 0.95 });
    }
    await expect.poll(() => graph.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    const name = row.locator("[title]").filter({ hasText: "Document edit" }).first();
    await expect(name).toBeVisible();
    await expect.poll(() => name.evaluate(el => el.clientWidth)).toBeGreaterThanOrEqual(70);
    const reference = row.getByRole("button", { name: "Reference to input box" });
    await reference.click({ trial: true, timeout: 10000 });
    if (width !== 1440) await page.keyboard.press("Escape");
  }
  await row.getByRole("button", { name: "Reference to input box" }).click();
  const excerpt = page.getByTestId("composer-quote").locator("p");
  await expect(excerpt).toContainText("History node: Document edit");
  const role = page.getByTestId("composer-quote").getByRole("combobox");
  await expect(role).toBeVisible();
  await role.selectOption("uses");
  await expect(role).toHaveValue("uses");
  await expect.poll(() => excerpt.evaluate(node => {
    const card = node.parentElement!;
    const text = node.getBoundingClientRect();
    const select = card.querySelector("select")!.getBoundingClientRect();
    return text.width > card.clientWidth * 0.8 && text.top >= select.bottom &&
      card.scrollWidth <= card.clientWidth + 1;
  })).toBe(true);
});


test("a stale local catalog stops after two reads and refresh adopts the new version", async ({ page }) => {
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const published = "2026-01-02T00:00:00Z";
  const source = {
    id: "local-test-source", title: "Local notes", file_name: "notes.pdf", source_type: "local_file",
    mime_type: "application/pdf", size_bytes: 100, status: "ready", structure_status: "ready",
    structure_strategy: "native_directory_v1", structure_updated_at: published,
    created_at: published, updated_at: published, metadata: { content_hash: "a".repeat(64), catalog_version: 2 },
  };
  const catalog = (version: number) => ({
    source, status: "ready", strategy: "native_directory_v1", catalog_version: version,
    catalog_updated_at: version === 2 ? published : "2026-01-01T00:00:00Z",
    source_content_hash: source.metadata.content_hash, directory_status: "complete",
    chapters: [], chapter_count: 0, warnings: [], directory_gaps: [], remaining_work: [], recent_tool_activity: [],
  });
  let version = 1;
  let reads = 0;
  await page.route("**/api/packages/*/sources", route => route.fulfill({ json: [source] }));
  await page.route("**/api/packages/*/sources/catalogs", route => route.fulfill({ json: { catalogs: [catalog(1)] } }));
  await page.route("**/api/packages/*/sources/local-test-source/catalog", route => {
    reads += 1;
    return route.fulfill({ json: catalog(version) });
  });
  const expand = page.getByRole("button", { name: /Expand right sidebar|Expand right column/ });
  if (await expand.isVisible()) await expand.click();
  await page.getByRole("button", { name: "Sources", exact: true }).click();
  await expect.poll(() => reads).toBe(2);
  await page.waitForTimeout(750);
  expect(reads).toBe(2);
  version = 2;
  await page.getByRole("button", { name: "Refresh data status", exact: true }).click();
  await expect.poll(() => reads).toBe(3);
  await page.waitForTimeout(750);
  expect(reads).toBe(3);
});

test("chat shows both indented course changes before the confirmation controls", async ({ page }) => {
  const diff = "[1] 1. 门票\n− 10\n+ 12\n\n[2] 2. 例题\n− 30\n+ 36";
  const message = [
    "**待确认的课程修改 · 2**",
    diff.split("\n").map(line => line && "    " + line).join("\n"),
    "输入以下命令应用全部修改，或取消预览",
    "`/apply 0123456789abcd` · `/discard 0123456789abcd`",
  ].join("\n\n");
  await page.setContent(markdownToChatHtml(message));
  const panel = page.locator("pre");
  await expect(panel).toHaveCount(1, { timeout: 1000 });
  expect(await panel.innerText()).toBe(diff);
  await expect(panel).toBeVisible();
  await expect(page.locator("pre ~ p code")).toHaveText(["/apply 0123456789abcd", "/discard 0123456789abcd"]);
});

test("indented excerpts preserve literal content and leave fenced code alone", async ({ page }) => {
  const excerpt = '<img src=x onerror="alert(1)">\n$$x^2$$\n    [link](https://example.org)';
  const quote = excerpt.split("\n").map(line => "    " + line).join("\n");
  const html = markdownToChatHtml(quote + "\n\n**End**");
  await page.setContent(html);
  expect(await page.locator("pre").allTextContents()).toEqual([excerpt]);
  await expect(page.locator("img, a, .katex, button")).toHaveCount(0);
  await expect(page.locator("strong")).toHaveText("End");
  await page.setContent(markdownToChatHtml("```js\n    const value = 42;\n```"));
  await expect(page.locator("pre code")).toContainText("const value = 42;");
});

test("retired settings cannot bring back node authoring",async ({page})=>{
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  await page.evaluate(() => localStorage.setItem("openclass.studio.multiNodeEditing", "on"));
  await page.reload();
  const toggle=page.getByRole("switch",{name:"Allow AI to edit multiple nodes on request"});
  const limit=page.getByRole("combobox",{name:"Parallel tasks"});
  await expect(page.getByPlaceholder("Send a message to OpenClass...")).toBeVisible();
  await expect(limit).toHaveCount(0);
  await expect(toggle).toHaveCount(0);
});

test("a compact chat final restores every snapshot before dispatch and preserves the saved revision", async () => {
  const originalFetch = globalThis.fetch;
  const key = "a".repeat(64);
  const board = { id: "page", title: "原理", content_text: "📐", content_html: "<p>📐</p>", content_json: {}, page_settings: {} };
  const ref = { $history_document_ref: key };
  const wire = {
    ridoc_revision: "v2", chatbot_message: "已保存",
    course_view: {
      document_order: [key], document_table: { [key]: board },
      course_package: { ridoc_revision: "v2", lessons: [{ board_document: ref, history_graph: {
        commits: [{ id: "old", snapshot: ref, metadata: { arbitrary: ref } }, { id: "new", snapshot: ref }],
        branches: { main: { replay_documents: { old: ref, new: ref } } },
      } }] },
    },
  };
  let requestView = "";
  globalThis.fetch = async (_url, init) => {
    requestView = new Headers(init?.headers).get("X-OpenClass-History-View") ?? "";
    const data = new TextEncoder().encode("event: final\ndata: " + JSON.stringify(wire) + "\n\n");
    const cut = data.indexOf(0xf0) + 1;
    return new Response(new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(data.slice(0, cut));
        controller.enqueue(data.slice(cut));
        controller.close();
      },
    }));
  };
  try {
    const delivered: unknown[] = [];
    const receive = () => streamRequest("/test/chat/stream", {}, { onFinal: final => { delivered.push(final); } });
    const final = await receive();
    expect(requestView).toBe("chat-v1");
    expect(delivered).toEqual([final]);
    expect(final.chatbot_message).toBe("已保存");
    expect(final.ridoc_revision).toBe("v2");
    expect(final.course_package.ridoc_revision).toBe("v2");
    const lesson = final.course_package.lessons[0];
    expect(lesson.board_document).toEqual(board);
    expect(lesson.history_graph.commits[0].metadata?.arbitrary).toEqual(ref);
    expect(lesson.history_graph.commits[1].snapshot).toBe(lesson.board_document);
    expect(lesson.history_graph.branches.main.replay_documents?.old).toBe(lesson.board_document);
    expect(lesson.history_graph.branches.main.replay_documents?.new).toBe(lesson.board_document);
    wire.course_view.document_table = {};
    await expect(receive()).rejects.toThrow();
    expect(delivered).toEqual([final]);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

async function openLocalPair(page: Page) {
  const stamp = Date.now();
  const current = `Current ${stamp}`;
  const previous = `Previous ${stamp}`;
  const origin = process.env.OPENCLASS_STUDIO_E2E_API || "http://127.0.0.1:8510";
  await page.goto("/studio");
  await page.getByRole("button", { name: "OpenClass User Avatar", exact: true }).waitFor();
  const sample = await page.evaluate(async ({ api, current, previous }) => {
    async function create(route: string, data: object) {
      const response = await fetch(api + route, {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      });
      if (!response.ok) throw new Error(await response.text());
      return response.json();
    }
    const workspace = await create("/api/packages", { title: "Shared local file", summary: "" });
    let course = workspace.packages.find((item: { id: string }) => item.id === workspace.active_package_id);
    for (const topic of [previous, current]) {
      course = await create("/api/lessons/generate", {
        start_blank: true, target_package_id: course.id, expected_ridoc_revision: course.ridoc_revision, topic,
      });
    }
    return { packageId: course.id as string, active: course.active_lesson_id as string,
      other: course.lessons.find((item: { id: string }) => item.id !== course.active_lesson_id).id as string };
  }, { api: origin, current, previous });
  await page.goto("/studio?lesson=" + sample.active);
  await expect(page.locator(".ProseMirror").first()).toHaveAttribute("contenteditable", "true");
  const tab = (id: string) => page.locator(`[data-lesson-tab="${id}"]`);
  const remove = (id: string) => tab(id).getByRole("button", { name: /Delete course:/ });
  return { ...sample, tab, remove, current, previous, origin };
}

test("a failed draft save prevents deleting another lesson in the same local file", async ({ page }) => {
  const sample = await openLocalPair(page);
  const editor = page.locator(".ProseMirror").first();
  const previous = page.locator(`[data-lesson-tab="${sample.other}"]`);
  await expect(editor).toHaveAttribute("contenteditable", "true");
  await expect(previous).toBeVisible();
  const writes: string[] = [];
  page.on("request", req => {
    if (req.method() === "POST" && /\/lessons\/[^/]+\/delete$/.test(new URL(req.url()).pathname)) writes.push(req.url());
  });
  const savePath = "**/document/save*";
  await page.route(savePath, route => route.fulfill({ status: 503, json: { detail: "Local save unavailable" } }));
  await editor.fill("Keep this unsaved paragraph.");
  const remove = previous.getByRole("button", { name: /Delete course:/ });
  page.once("dialog", dialog => dialog.accept());
  await remove.press("Enter");
  await expect(page.getByText(/Local save unavailable/).first()).toBeVisible();
  await expect(editor).toContainText("Keep this unsaved paragraph.");
  await expect(previous).toBeVisible();
  expect(writes).toHaveLength(0);
  await page.unroute(savePath);
  page.once("dialog", dialog => dialog.accept());
  await remove.press("Enter");
  await expect(previous).toHaveCount(0);
  expect(writes).toHaveLength(1);
  await page.reload();
  await expect(editor).toContainText("Keep this unsaved paragraph.");
});

test("an original citation reserves a tab before download, and a blocked tab reports the problem", async ({ page }) => {
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  await page.route("**/api/course-package*", async route => {
    if (route.request().method() !== "GET") return route.continue();
    const course = decodeCourseView(await (await route.fetch()).json());
    const lesson = course.lessons.find(item => item.id === course.active_lesson_id)!;
    const graph = lesson.history_graph;
    const initial = graph.commits[0];
    const id = "local-citation-example";
    graph.commits.push({ ...initial, id, label: "Question", message: "Show the original",
      parent_ids: [initial.id], snapshot: lesson.board_document, metadata: {
        kind: "source_qa", history_node_kind: "chat", user_message: "Show the original", assistant_message: "Use this document.",
        source_citations: [{ evidence_id: "local-evidence", source_id: "test-original", source_title: "Local example",
          source_content_hash: "a".repeat(64), parser_run_id: "local", citation_number: 1,
          page_start: 2, page_end: 2, section_path: [], excerpt: "Local line", chunk_ids: [], block_ids: [] }],
      } });
    graph.branches[graph.current_branch].head_commit_id = id;
    await route.fulfill({ json: course });
  });
  let release!: () => void;
  const allowed = new Promise<void>(resolve => { release = resolve; });
  let downloads = 0;
  await page.route("**/sources/test-original/download", async route => {
    downloads++;
    await allowed;
    await route.fulfill({ contentType: "text/plain", body: "Local line" });
  });
  await page.reload();
  const disclosure = page.getByText("Data basis", { exact: true }).first();
  await expect(disclosure).toBeVisible();
  await disclosure.click();
  const citation = page.getByRole("button", { name: /Local example.*Page 2/ }).first();
  const popup = page.waitForEvent("popup");
  await citation.click();
  const tab = await popup;
  await expect(tab.locator("body")).toContainText("Opening the original file");
  expect(await tab.evaluate(() => window.opener === null)).toBe(true);
  release();
  await expect(tab.locator("body")).toContainText("Local line");
  await tab.close();
  await page.evaluate(() => { window.open = () => null; });
  await citation.click();
  await expect(page.getByText(/Allow pop-up windows/).first()).toBeVisible();
  expect(downloads).toBe(1);
});

for (const input of ["button", "Enter"]) {
  test(`an explicit source scope without text can be sent by ${input}`, async ({ page }) => {
    await page.route("**/api/ai-models", async route => {
      const models = await (await route.fetch()).json();
      for (const option of models.text) option.enabled = true;
      await route.fulfill({ json: models });
    });
    await page.goto("/studio");
    await openLocalCourses(page);
    await createLocalCourse(page);
    const stamp = new Date().toISOString();
    const source = {
      id: "local-notes", title: "Local notes", file_name: "notes.md", mime_type: "text/markdown",
      source_type: "local_file", status: "ready", size_bytes: 20, structure_status: "ready",
      created_at: stamp, updated_at: stamp, metadata: { source_backend: "local", processing_mode: "ordinary",
        content_hash: "a".repeat(64), basic_read_status: "ready", original_read_ready: true },
    };
    await page.route("**/api/packages/*/sources", route => route.fulfill({ json: [source] }));
    await page.route("**/api/packages/*/sources/catalogs", route => route.fulfill({ json: { catalogs: [] } }));
    await page.route("**/chat/stream", route => route.fulfill({ status: 503, json: { detail: "Offline fixture" } }));
    const toggle = page.getByRole("button", { name: /Expand right sidebar|Expand right column/ });
    if (await toggle.isVisible()) await toggle.click();
    await page.getByRole("button", { name: "Sources", exact: true }).click();
    const send = page.getByRole("button", { name: "Send message", exact: true });
    await expect(send).toBeDisabled();
    await page.getByRole("button", { name: "Use entire source for Q&A: Local notes" }).click();
    await expect(send).toBeEnabled();
    const sent = page.waitForRequest(req => req.method() === "POST" && req.url().endsWith("/chat/stream"), { timeout: 15000 });
    if (input === "button") await send.click();
    else await page.getByPlaceholder("Ask about the content of the selected data").press("Enter");
    const body = (await sent).postDataJSON();
    expect(body.message).toBeTruthy();
    expect(body.source_query_scope.refs).toMatchObject([{ source_ingestion_id: source.id, source_content_hash: source.metadata.content_hash }]);
  });
}

test("local tabs block destructive actions while a previous board is loading", async ({ page }) => {
  const sample = await openLocalPair(page);
  const switchTab = sample.tab(sample.other).getByRole("button", { name: /^Previous/ });
  const hold = Promise.withResolvers<void>();
  const started = Promise.withResolvers<void>();
  await page.route(`**/api/lessons/${sample.other}/open`, async route => {
    const response = await route.fetch();
    started.resolve();
    await hold.promise;
    await route.fulfill({ response });
  });
  try {
    await switchTab.click();
    await started.promise;
    await expect(switchTab).toHaveAttribute("aria-busy", "true");
    await expect(sample.remove(sample.other)).toBeDisabled({ timeout: 2500 });
    await expect(page.getByRole("button", { name: "Create page", exact: true })).toBeDisabled();
  } finally {
    hold.resolve();
  }
  await expect(page.getByLabel("Document title")).toHaveValue(sample.previous);
  await expect(sample.remove(sample.other)).toBeEnabled();
});

test("local tabs keep confirmed deletion visible and restore the saved lesson from this device", async ({ page }) => {
  const sample = await openLocalPair(page);
  const board = page.locator(".ProseMirror").first();
  const note = "The saved board returns with its revision.";
  const saving = page.waitForResponse(response => response.url().includes("/document/save") && response.request().method() === "POST");
  await board.fill(note);
  expect((await saving).ok()).toBe(true);
  const history = async () => {
    const result = await page.request.get(`${sample.origin}/api/lessons/${sample.active}/history/nodes?scope=all`);
    expect(result.ok(), await result.text()).toBeTruthy();
    return (await result.json()).nodes.map((node: { id: string }) => node.id);
  };
  const originalHistory = await history();
  expect(originalHistory.length).toBeGreaterThan(1);
  const hold = Promise.withResolvers<void>();
  await page.route(`**/api/lessons/${sample.active}/delete*`, async route => {
    await hold.promise;
    await route.continue();
  });
  const button = sample.remove(sample.active);
  try {
    const confirming = page.waitForEvent("dialog");
    const click = button.press("Enter");
    const prompt = await confirming;
    const text = prompt.message();
    await prompt.accept();
    await click;
    expect(text).toContain("Courses on this device");
    await expect(button).toHaveAttribute("aria-busy", "true");
    await expect(button).toHaveCSS("opacity", "1", { timeout: 2500 });
  } finally {
    hold.resolve();
  }
  await expect(page.getByLabel("Document title")).toHaveValue(sample.previous);
  await expect(sample.tab(sample.active)).toHaveCount(0);
  await openLocalCourses(page);
  const reading = page.waitForResponse(response => new URL(response.url()).pathname === "/api/account/recently-deleted");
  await page.getByRole("button", { name: "Recently deleted", exact: true }).click({ timeout: 4000 });
  const items = (await (await reading).json()).items;
  const deleted = items.find((item: { title: string }) => item.title === sample.current);
  expect(deleted).toBeTruthy();
  const restoring = page.waitForRequest(request => request.method() === "POST" &&
    new URL(request.url()).pathname === `/api/account/recently-deleted/${deleted.id}/restore`);
  await page.getByRole("button", { name: `Restore and open: ${sample.current}`, exact: true }).click();
  expect((await restoring).postDataJSON()).toEqual({
    expected_revision: deleted.revision, expected_target_revision: deleted.target_revision,
  });
  await expect(page.getByLabel("Document title")).toHaveValue(sample.current);
  await expect(board).toContainText(note);
  await page.reload();
  await expect(board).toContainText(note);
  await expect(sample.tab(sample.other)).toBeVisible();
  expect(await history()).toEqual(originalHistory);
  await openLocalCourses(page);
  const refreshed = page.waitForResponse(response => new URL(response.url()).pathname === "/api/account/recently-deleted");
  await page.getByRole("button", { name: "Recently deleted", exact: true }).click();
  expect((await (await refreshed).json()).items.map((item: { id: string }) => item.id)).not.toContain(deleted.id);
  await expect(page.getByRole("button", { name: `Restore and open: ${sample.current}`, exact: true })).toHaveCount(0);
});

test.describe("touch controls on this device", () => {
  test.use({ hasTouch: true, colorScheme: "dark" });
  test("local tabs expose the touch target and cancellation makes no delete request", async ({ page }, info) => {
    const sample = await openLocalPair(page);
    await page.setViewportSize({ width: 390, height: 844 });
    const toolbar = page.getByRole("button", { name: "Expand top and editor toolbar" });
    await expect(toolbar).toBeVisible();
    await toolbar.tap();
    const button = sample.remove(sample.active);
    await expect(sample.tab(sample.active).getByRole("button", { name: /^Current/ })).toBeInViewport({ ratio: 0.95 });
    await expect(button).toBeInViewport({ ratio: 0.95 });
    await page.screenshot({ path: info.outputPath("local-delete-touch.png") });
    await expect(button).toHaveCSS("opacity", "1", { timeout: 2500 });
    const target = await button.boundingBox();
    expect(target?.width).toBeGreaterThanOrEqual(44);
    expect(target?.height).toBeGreaterThanOrEqual(44);
    let deletes = 0;
    page.on("request", request => {
      if (request.method() === "POST" && new URL(request.url()).pathname.endsWith("/delete")) deletes++;
    });
    const confirming = page.waitForEvent("dialog");
    const tap = button.tap();
    const prompt = await confirming;
    const text = prompt.message();
    await prompt.dismiss();
    await tap;
    expect(text).toContain(sample.current);
    expect(text).toContain("Recently deleted");
    expect(deletes).toBe(0);
    await expect(page.getByLabel("Document title")).toHaveValue(sample.current);
  });
});

test("local recovery protects unsaved board text and requires a fresh confirmation after a revision conflict", async ({ page }, info) => {
  const sample = await openLocalPair(page);
  page.once("dialog", prompt => prompt.accept());
  await sample.remove(sample.other).press("Enter");
  await expect(sample.tab(sample.other)).toHaveCount(0);
  const board = page.locator(".ProseMirror").first();
  const note = "Keep my edit in the surviving local page.";
  type LocalCourse = {
    id: string; active_lesson_id: string; ridoc_revision: string;
    lessons: { id: string; board_document: { content_text: string } }[];
  };
  const savedCourse = async (): Promise<LocalCourse> => {
    const response = await page.request.get(`${sample.origin}/api/course-package?lesson_id=${sample.active}`);
    expect(response.ok(), await response.text()).toBeTruthy();
    return response.json();
  };
  const successful: { package_id: string; lesson_id: string }[] = [];
  const failedSave = "**/document/save*";
  await page.route(failedSave, route => route.fulfill({ status: 503, json: { detail: "Write temporarily unavailable" } }));
  await board.fill(note);
  const restores: { revision: string; target: string }[] = [];
  page.on("request", request => {
    if (request.method() !== "POST" || !new URL(request.url()).pathname.endsWith("/restore")) return;
    const body = request.postDataJSON();
    restores.push({ revision: body.expected_revision, target: body.expected_target_revision });
  });
  await openLocalCourses(page);
  await page.getByRole("button", { name: "Recently deleted", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Recently deleted", exact: true });
  const restore = dialog.getByRole("button", { name: `Restore and open: ${sample.previous}`, exact: true });
  await restore.click();
  await expect(dialog.getByRole("alert")).toContainText("Save the current board");
  await expect(board).toContainText(note);
  expect(restores).toHaveLength(0);

  await page.unroute(failedSave);
  const conflict = page.waitForResponse(response => response.request().method() === "POST" && new URL(response.url()).pathname.endsWith("/restore"));
  await restore.click();
  expect((await conflict).status()).toBe(409);
  const beforeRestore = await savedCourse();
  expect(beforeRestore.id).toBe(sample.packageId);
  expect(beforeRestore.lessons.map(item => item.id)).toEqual([sample.active]);
  expect(beforeRestore.lessons[0].board_document.content_text).toContain(note);
  await expect(dialog.getByRole("alert")).toContainText("Refresh the list");
  await expect(restore).toHaveCount(0);
  expect(restores).toHaveLength(1);
  await dialog.getByRole("button", { name: "Refresh list" }).click();
  await expect(restore).toBeEnabled();
  await page.screenshot({ path: info.outputPath("local-recovery-ready.png") });
  const hold = Promise.withResolvers<void>();
  await page.route("**/api/account/recently-deleted/*/restore", async route => {
    await hold.promise;
    const response = await route.fetch();
    if (response.ok()) successful.push(await response.json());
    await route.fulfill({ response });
  });
  try {
    await restore.click();
    await expect(restore).toHaveAttribute("aria-busy", "true");
    await page.keyboard.press("Escape");
    await expect(dialog).toBeVisible();
    await expect(restore).toBeDisabled();
    await expect(dialog.getByRole("button", { name: "Close dialog" })).toBeDisabled();
  } finally {
    hold.resolve();
  }
  await expect(page.getByLabel("Document title")).toHaveValue(sample.previous);
  expect(restores).toHaveLength(2);
  expect(restores[0].revision).toBe(restores[1].revision);
  expect(restores[0].target).not.toBe(restores[1].target);
  expect(restores[1].target).toBe(beforeRestore.ridoc_revision);
  expect(successful).toEqual([{ package_id: sample.packageId, lesson_id: sample.other }]);
  const restored = await savedCourse();
  expect(restored.id).toBe(sample.packageId);
  expect(restored.ridoc_revision).not.toBe(beforeRestore.ridoc_revision);
  expect(restored.lessons.map(item => item.id).sort()).toEqual([sample.active, sample.other].sort());
  expect(restored.lessons.find(item => item.id === sample.active)?.board_document.content_text).toContain(note);

  // Keep address resolution pending through reload, after the editor has switched.
  const release = Promise.withResolvers<void>();
  const pending = Promise.withResolvers<void>();
  await page.route("**/api/workspace/routes?*", async route => {
    if (new URL(route.request().url()).searchParams.get("lesson_id") !== sample.active) return route.continue();
    pending.resolve();
    await release.promise;
    await route.continue();
  });
  try {
    await sample.tab(sample.active).getByRole("button", { name: /^Current/ }).click();
    await expect(board).toContainText(note);
    await pending.promise;
    const address = new URL(page.url());
    const read = page.waitForResponse(r => r.request().method() === "GET" && new URL(r.url()).pathname === "/api/course-package");
    await page.reload({ waitUntil: "domcontentloaded" });
    const response = await read;
    const reopened = await response.json() as LocalCourse;
    const requested = new URL(response.url()).searchParams.get("lesson_id");
    const evidence = { priorLesson: sample.other, selectedLesson: sample.active, address: address.pathname + address.search,
      requested, loaded: reopened.active_lesson_id, beforeRestore: beforeRestore.ridoc_revision, restored: restored.ridoc_revision,
      reloaded: reopened.ridoc_revision, successCount: successful.length, storedTextMatches: reopened.lessons.some(
        item => item.id === sample.active && item.board_document.content_text.includes(note)) };
    await info.attach("restored lesson and reload", { body: JSON.stringify(evidence), contentType: "application/json" });
    console.log("RESTORE-RELOAD", JSON.stringify(evidence));
    expect(requested).toBe(sample.active);
    expect(reopened.active_lesson_id).toBe(sample.active);
    expect(reopened.ridoc_revision).toBe(restored.ridoc_revision);
    expect(address.searchParams.get("lesson")).toBe(sample.active);
  } finally {
    release.resolve();
  }
  const canonical = await page.request.get(`${sample.origin}/api/workspace/routes?lesson_id=${sample.active}`);
  expect(canonical.ok(), await canonical.text()).toBeTruthy();
  const route = await canonical.json();
  expect(route.lesson_id).toBe(sample.active);
  await expect(page).toHaveURL(url => url.pathname === route.canonical_path);
  await expect(page.getByLabel("Document title")).toHaveValue(sample.current);
  await expect(board).toContainText(note);
  expect(restores).toHaveLength(2);
  expect(successful).toHaveLength(1);
});

async function openStandalonePair(page: Page) {
  await page.goto("/studio");
  await page.getByRole("button", { name: "OpenClass User Avatar", exact: true }).waitFor();
  const origin = process.env.OPENCLASS_STUDIO_E2E_API || "http://127.0.0.1:8510";
  const pair = await page.evaluate(async api => {
    const ids: string[] = [];
    for (const topic of ["Keep locally", "Remove locally"]) {
      const response = await fetch(api + "/api/lessons/generate", {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ start_blank: true, topic }),
      });
      if (!response.ok) throw new Error(await response.text());
      ids.push((await response.json()).active_lesson_id);
    }
    return ids;
  }, origin);
  await page.goto(`/studio?lesson=${pair[1]}`);
  await expect(page.locator(`[data-lesson-tab="${pair[0]}"]`)).toBeVisible();
  return pair;
}

for (const lost of ["tabs", "open"]) {
  test(`a lost local ${lost} read after removing a standalone course cannot reopen the deleted editor`, async ({ page }) => {
    const pair = await openStandalonePair(page);
    const removed = page.locator(`[data-lesson-tab="${pair[1]}"]`);
    await expect(page.getByLabel("Document title")).toHaveValue("Remove locally");
    let failed = 0;
    let deletes = 0;
    page.on("request", request => {
      if (request.method() === "POST" && new URL(request.url()).pathname.endsWith("/delete")) deletes++;
    });
    await page.route(lost === "tabs" ? "**/api/workspace/tabs" : "**/api/lessons/*/open", route => {
      if (failed || !deletes || route.request().method() === "OPTIONS") return route.continue();
      failed++;
      return route.fulfill({ status: 503, json: { detail: "Temporary failure after removal" } });
    });
    page.once("dialog", prompt => prompt.accept());
    await removed.getByRole("button", { name: /Delete course:/ }).press("Enter");
    await expect(removed).toHaveCount(0);
    await expect(page.locator(".ProseMirror").first()).toHaveAttribute("contenteditable", "true");
    await expect(page.getByLabel("Document title")).not.toHaveValue("Remove locally");
    await expect(page.locator(`[data-lesson-tab="${pair[0]}"]`)).toBeVisible();
    expect(deletes).toBe(1);
    expect(failed).toBe(1);
    await page.reload();
    await expect(removed).toHaveCount(0);
    await expect(page.locator(".ProseMirror").first()).toHaveAttribute("contenteditable", "true");
    await expect(page.getByLabel("Document title")).not.toHaveValue("Remove locally");
  });
}

test("the local file list opens consecutive lessons and dismisses the active one", async ({ page }) => {
  const sample = await openLocalPair(page);
  for (const title of [sample.previous, sample.current, sample.current]) {
    await openLocalCourses(page);
    const dialog = page.getByRole("dialog", { name: "Local courses", exact: true });
    await dialog.getByRole("button", { name: title, exact: true }).click();
    await expect(dialog).toHaveCount(0, { timeout: 5000 });
    await expect(page.getByLabel("Document title")).toHaveValue(title, { timeout: 5000 });
  }
  await openLocalCourses(page);
  await createLocalCourse(page);
  await expect(page.getByLabel("Document title")).not.toHaveValue(sample.current);
});

test("a local sibling deletion preserves text entered while its response is in flight", async ({ page }) => {
  const sample = await openLocalPair(page);
  const hold = Promise.withResolvers<void>();
  const committed = Promise.withResolvers<void>();
  await page.route(`**/api/lessons/${sample.other}/delete*`, async route => {
    const response = await route.fetch();
    committed.resolve();
    await hold.promise;
    await route.fulfill({ response });
  });
  const board = page.locator(".ProseMirror").first();
  const note = "This paragraph was typed after confirming the deletion.";
  page.once("dialog", prompt => prompt.accept());
  const saved = page.waitForResponse(response => response.url().includes("/document/save") && response.request().method() === "POST");
  try {
    await sample.remove(sample.other).press("Enter");
    await committed.promise;
    await board.fill(note);
  } finally {
    hold.resolve();
  }
  await expect(sample.tab(sample.other)).toHaveCount(0);
  await expect(board).toContainText(note);
  expect((await saved).ok()).toBeTruthy();
  await page.reload();
  await expect(board).toContainText(note);
});

test("local recovery protects an unsent message and lets the reader retry a failed listing", async ({ page }, info) => {
  const sample = await openLocalPair(page);
  page.once("dialog", prompt => prompt.accept());
  await sample.remove(sample.other).press("Enter");
  await expect(sample.tab(sample.other)).toHaveCount(0);
  const input = page.getByPlaceholder("Send a message to OpenClass...");
  await input.fill("Do not discard my unsubmitted question.");
  let restores = 0;
  let reads = 0;
  page.on("request", request => {
    if (request.method() === "POST" && new URL(request.url()).pathname.endsWith("/restore")) restores++;
  });
  await page.route("**/api/account/recently-deleted", route => {
    if (route.request().method() === "GET" && !reads++) {
      return route.fulfill({ status: 503, json: { detail: "Local index is temporarily unavailable" } });
    }
    return route.continue();
  });
  await openLocalCourses(page);
  await page.getByRole("button", { name: "Recently deleted", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Recently deleted", exact: true });
  await expect(dialog.getByRole("alert")).toContainText("Local index is temporarily unavailable");
  await dialog.getByRole("button", { name: "Refresh list" }).click();
  const restore = dialog.getByRole("button", { name: `Restore and open: ${sample.previous}` });
  await expect(restore).toBeVisible();
  await page.setViewportSize({ width: 320, height: 780 });
  await expect(page.locator("[data-openclass-studio-root]")).toHaveAttribute("data-studio-mobile", "true");
  await expect(dialog).toBeInViewport({ ratio: 0.95 });
  await expect.poll(() => dialog.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await page.screenshot({ path: info.outputPath("local-recovery-mobile.png") });
  await restore.click();
  await expect(dialog.getByRole("alert")).toContainText("unsent message");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(input).toHaveValue("Do not discard my unsubmitted question.");
  expect(restores).toBe(0);
});

test("a new local lesson immediately gets its own address and late metadata cannot undo another switch", async ({ page }) => {
  const sample = await openLocalPair(page);
  const previous = await page.request.get(`${sample.origin}/api/workspace/routes?lesson_id=${sample.other}`);
  const previousAddress = (await previous.json()).canonical_path;
  await page.goto(`/studio?lesson=${sample.active}&tag=a&tag=b#board`);
  await expect(page.getByLabel("Document title")).toHaveValue(sample.current);
  const release = Promise.withResolvers<void>();
  const writingAddress = Promise.withResolvers<string>();
  const completed = Promise.withResolvers<void>();
  await page.route("**/api/workspace/routes?*", async route => {
    const id = new URL(route.request().url()).searchParams.get("lesson_id");
    if (!id || id === sample.active || id === sample.other) return route.continue();
    const response = await route.fetch();
    writingAddress.resolve(id);
    await release.promise;
    await route.fulfill({ response });
    completed.resolve();
  });
  try {
    const created = page.waitForResponse(r => r.request().method() === "POST" &&
      new URL(r.url()).pathname === "/api/lessons/generate");
    await page.getByRole("button", { name: "Create page", exact: true }).click();
    const receipt = await (await created).json();
    const id = receipt.created_lesson.id;
    expect(await writingAddress.promise).toBe(id);
    await expect(sample.tab(id).locator('[aria-current="page"]')).toBeVisible();
    const url = new URL(page.url());
    expect(url.pathname).toBe("/studio");
    expect(url.searchParams.get("lesson")).toBe(id);
    expect(url.searchParams.getAll("tag")).toEqual(["a", "b"]);
    expect(url.hash).toBe("#board");
    await sample.tab(sample.other).getByRole("button", { name: /^Previous/ }).click();
    await expect(page.getByLabel("Document title")).toHaveValue(sample.previous);
    await expect(page).toHaveURL(next => next.pathname === previousAddress);
  } finally {
    release.resolve();
  }
  await completed.promise;
  await page.reload();
  await expect(page.getByLabel("Document title")).toHaveValue(sample.previous);
  await expect(page).toHaveURL(url => url.pathname === previousAddress && !url.searchParams.has("lesson"));
  expect(new URL(page.url()).searchParams.getAll("tag")).toEqual(["a", "b"]);
  expect(new URL(page.url()).hash).toBe("#board");
});

test("local creation uses the revision returned by the board save it awaited", async ({ page }) => {
  const sample = await openLocalPair(page);
  const editor = page.locator(".ProseMirror").first();
  const note = "Keep the edit that is saved by the create command.";
  const hold = Promise.withResolvers<void>();
  const saving = Promise.withResolvers<void>();
  let creates = 0;
  page.on("request", request => {
    if (request.method() === "POST" && new URL(request.url()).pathname === "/api/lessons/generate") creates++;
  });
  await page.route("**/document/save?*", async route => {
    saving.resolve();
    await hold.promise;
    await route.continue();
  });
  const saved = page.waitForResponse(response => new URL(response.url()).pathname.endsWith("/document/save"));
  const created = page.waitForResponse(response => new URL(response.url()).pathname === "/api/lessons/generate");
  try {
    await editor.fill(note);
    await page.getByRole("button", { name: "Create page", exact: true }).click();
    await saving.promise;
    expect(creates).toBe(0);
  } finally {
    hold.resolve();
  }
  const save = await saved;
  expect(save.ok(), await save.text()).toBeTruthy();
  const revision = (await save.json()).ridoc_revision;
  expect(revision).toBeTruthy();
  const result = await created;
  expect(result.request().postDataJSON().target_package_id).toBe(sample.packageId);
  expect(result.request().postDataJSON().expected_ridoc_revision, `create returned ${result.status()}`).toBe(revision);
  expect(result.ok(), await result.text()).toBeTruthy();
  const receipt = await result.json();
  expect(receipt.ridoc_revision).not.toBe(revision);
  await expect(sample.tab(receipt.created_lesson.id).locator('[aria-current="page"]')).toBeVisible();
  await expect(editor).toBeEmpty();
  await sample.tab(sample.active).getByRole("button", { name: /^Current/ }).click();
  await expect(editor).toContainText(note);
  await page.reload();
  await expect(editor).toContainText(note);
  await expect(page.locator("[data-lesson-tab]")).toHaveCount(3);
  expect(creates).toBe(1);
});

test("a delayed local creation receipt keeps the newer selection and its draft", async ({ page }) => {
  const sample = await openLocalPair(page);
  const editor = page.locator(".ProseMirror").first();
  const hold = Promise.withResolvers<void>();
  const committed = Promise.withResolvers<string>();
  await page.route("**/api/lessons/generate?*", async route => {
    const response = await route.fetch();
    committed.resolve((await response.json()).created_lesson.id);
    await hold.promise;
    await route.fulfill({ response });
  });
  const create = page.getByRole("button", { name: "Create page", exact: true });
  const received = page.waitForResponse(response => new URL(response.url()).pathname === "/api/lessons/generate");
  const first = "Save this newer revision while creation is pending.";
  const note = first + " Preserve this pending draft as well.";
  let newId = "";
  try {
    await create.click();
    newId = await committed.promise;
    await sample.tab(sample.other).getByRole("button", { name: /^Previous/ }).click();
    await expect(page.getByLabel("Document title")).toHaveValue(sample.previous);
    await expect(create).toBeDisabled();
    const firstSave = page.waitForResponse(response =>
      new URL(response.url()).pathname === `/api/lessons/${sample.other}/document/save`);
    await editor.fill(first);
    const saved = await firstSave;
    expect(saved.ok(), await saved.text()).toBeTruthy();
    await editor.fill(note);
  } finally {
    hold.resolve();
  }
  expect((await received).ok()).toBe(true);
  await expect(create).toBeEnabled();
  await expect(sample.tab(newId)).toHaveCount(1);
  await expect(sample.tab(sample.other).locator('[aria-current="page"]')).toBeVisible();
  await expect(editor).toContainText(note);
  await expect.poll(async () => {
    const snapshot = await page.request.get(`${sample.origin}/api/course-package?lesson_id=${sample.other}`);
    const lessons = (await snapshot.json()).lessons;
    return lessons.find((item: { id: string }) => item.id === sample.other)?.board_document.content_text;
  }, { timeout: 8000 }).toContain(note);
  await page.reload();
  await expect(page.getByLabel("Document title")).toHaveValue(sample.previous);
  await expect(editor).toContainText(note);
  await expect(sample.tab(newId)).toHaveCount(1);
});

test("a delayed open for a new standalone course cannot override a later local selection", async ({ page }) => {
  const [kept, initial] = await openStandalonePair(page);
  const title = page.getByLabel("Document title");
  await expect(title).toHaveValue("Remove locally");
  const hold = Promise.withResolvers<void>();
  const opened = Promise.withResolvers<string>();
  await page.route("**/api/lessons/*/open", async route => {
    if (new URL(route.request().url()).pathname === `/api/lessons/${kept}/open`) return route.continue();
    const response = await route.fetch();
    opened.resolve((await response.json()).active_lesson_id);
    await hold.promise;
    await route.fulfill({ response });
  });
  const create = page.getByRole("button", { name: "Create page", exact: true });
  const tab = (id: string) => page.locator(`[data-lesson-tab="${id}"]`);
  let generated = "";
  let refreshed: Promise<unknown>;
  try {
    await create.click();
    generated = await opened.promise;
    expect([initial, kept]).not.toContain(generated);
    await tab(kept).getByRole("button", { name: /^Keep locally/ }).click();
    await expect(title).toHaveValue("Keep locally");
    await expect(create).toBeDisabled();
    refreshed = page.waitForResponse(response => new URL(response.url()).pathname === "/api/workspace/tabs");
  } finally {
    hold.resolve();
  }
  await refreshed;
  await expect(tab(generated)).toHaveCount(1);
  await expect(tab(kept).locator('[aria-current="page"]')).toBeVisible({ timeout: 5000 });
  await expect(title).toHaveValue("Keep locally");
  await page.reload();
  await expect(title).toHaveValue("Keep locally");
  await expect(tab(generated)).toHaveCount(1);
});

test("local creation does not replace a board the reader continued typing on after the click", async ({ page }) => {
  const sample = await openLocalPair(page);
  const hold = Promise.withResolvers<void>();
  const created = Promise.withResolvers<string>();
  await page.route("**/api/lessons/generate?*", async route => {
    const response = await route.fetch();
    created.resolve((await response.json()).created_lesson.id);
    await hold.promise;
    await route.fulfill({ response });
  });
  const board = page.locator(".ProseMirror").first();
  const note = "Continue this thought while the new page is being created.";
  let nextId = "";
  try {
    await page.getByRole("button", { name: "Create page", exact: true }).click();
    nextId = await created.promise;
    await expect(board).toHaveAttribute("contenteditable", "true", { timeout: 3000 });
    await board.fill(note);
  } finally {
    hold.resolve();
  }
  await expect(sample.tab(nextId)).toHaveCount(1);
  await expect(page.getByLabel("Document title")).toHaveValue(sample.current, { timeout: 3500 });
  await expect(board).toContainText(note);
  await sample.tab(nextId).locator('[aria-busy]').first().click();
  await expect(board).toBeEmpty();
  await sample.tab(sample.active).getByRole("button", { name: /^Current/ }).click();
  await expect(board).toContainText(note);
  await page.reload();
  await expect(board).toContainText(note);
});

test("a failed local board save blocks creation and a retry adds exactly one page", async ({ page }) => {
  const sample = await openLocalPair(page);
  const editor = page.locator(".ProseMirror").first();
  const create = page.getByRole("button", { name: "Create page", exact: true });
  const note = "Do not create a page until the existing board is saved.";
  let attempts = 0;
  page.on("request", request => {
    if (request.method() === "POST" && new URL(request.url()).pathname === "/api/lessons/generate") attempts++;
  });
  const path = "**/document/save?*";
  await page.route(path, route => route.fulfill({ status: 503, json: { detail: "Board write failed" } }));
  await editor.fill(note);
  await create.click();
  await expect(page.getByText("Board write failed", { exact: true }).first()).toBeVisible();
  await expect(editor).toContainText(note);
  await expect(create).toBeEnabled();
  expect(attempts).toBe(0);
  await page.unroute(path);
  await create.click();
  await expect(page.locator("[data-lesson-tab]")).toHaveCount(3);
  await sample.tab(sample.active).getByRole("button", { name: /^Current/ }).click();
  await expect(editor).toContainText(note);
  expect(attempts).toBe(1);
});

for (const outcome of ["created", "rejected", "concurrent edit", "failed switch"] as const) {
  test(`a slow local page creation protects edits on the original page on ${outcome}`, async ({ page }) => {
    await page.clock.install();
    const sample = await openLocalPair(page);
    const board = page.locator(".ProseMirror").first();
    const create = page.getByRole("button", { name: "Create page", exact: true });
    const current = sample.tab(sample.active).locator('[aria-current="page"]');
    const savePath = `/api/lessons/${sample.active}/document/save`;
    const readOriginal = async () => {
      const response = await page.request.get(`${sample.origin}/api/course-package?lesson_id=${sample.active}`);
      expect(response.ok(), await response.text()).toBeTruthy();
      const course = await response.json();
      const lesson = course.lessons.find((item: { id: string }) => item.id === sample.active);
      return { revision: course.ridoc_revision, board: lesson.board_document, title: lesson.title };
    };
    const original = await readOriginal();
    const note = "This paragraph belongs to the original page.";
    const hold = Promise.withResolvers<void>();
    const ready = Promise.withResolvers<string>();
    await page.route("**/api/lessons/generate?*", async route => {
      if (outcome === "rejected") {
        ready.resolve(original.revision);
        await hold.promise;
        return route.fulfill({ status: 503, json: { detail: "Creation unavailable" } });
      }
      const receipt = await route.fetch();
      expect(receipt.ok(), await receipt.text()).toBeTruthy();
      ready.resolve((await receipt.json()).ridoc_revision);
      await hold.promise;
      await route.fulfill({ response: receipt });
    });
    const attempts: string[] = [];
    page.on("request", request => {
      if (request.method() === "POST" && new URL(request.url()).pathname === savePath) {
        attempts.push(request.postDataJSON().expected_ridoc_revision);
      }
    });
    const saved = page.waitForResponse(response => response.request().method() === "POST" &&
      new URL(response.url()).pathname === savePath);
    let revision = "";
    try {
      await create.click();
      revision = await ready.promise;
      await expect(create).toBeDisabled();
      await board.fill(note);
      await expect(board).toContainText(note);
      // Let the normal autosave interval elapse while creation's reply is still held.
      await page.clock.fastForward(3000);
      expect(attempts).toEqual([]);
      await expect(page.getByRole("status").filter({ hasText: "Unsaved changes" })).toBeInViewport();
      if (outcome === "failed switch") {
        await sample.tab(sample.other).getByRole("button", { name: /^Previous/ }).click();
        expect((await saved).status()).toBe(409);
        await expect(current).toBeVisible();
      } else if (outcome === "concurrent edit") {
        const other = await page.request.post(sample.origin + savePath, {
          headers: { Origin: new URL(page.url()).origin },
          data: {
            transaction_id: "other-editor", expected_ridoc_revision: revision,
            document: { ...original.board, title: "Another editor's title" },
          },
        });
        expect(other.ok(), await other.text()).toBeTruthy();
      }
    } finally {
      hold.resolve();
    }
    await expect(create).toBeEnabled();
    await expect(current).toBeVisible();
    await expect(board).toContainText(note);
    await page.clock.fastForward(3000);
    const response = await saved;
    expect(attempts).toEqual([outcome === "failed switch" ? original.revision : revision]);
    if (outcome === "concurrent edit" || outcome === "failed switch") {
      expect(response.status()).toBe(409);
      await expect(page.getByRole("alert").filter({ hasText: /revision changed/i })).toBeVisible();
      await page.clock.fastForward(3000);
      expect(attempts).toHaveLength(1);
      await expect(board).toContainText(note);
      const stored = await readOriginal();
      expect(stored.title).toBe(outcome === "concurrent edit" ? "Another editor's title" : sample.current);
      expect(stored.board.content_text).not.toContain(note);
    } else {
      expect(response.ok(), await response.text()).toBeTruthy();
      await expect.poll(async () => (await readOriginal()).board.content_text).toContain(note);
      await page.reload();
      await expect(board).toContainText(note);
      await expect(page.locator("[data-lesson-tab]")).toHaveCount(outcome === "created" ? 3 : 2);
    }
  });
}

test("portable styles and sections stay editable after reopening a local course", async ({page})=>{
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const editor=page.locator(".ProseMirror").first();
  const save=()=>page.waitForResponse(r=>r.request().method()==="POST" && r.url().includes("/document/save"));
  await editor.fill("First paragraph");
  await editor.press("End");
  await editor.press("Enter");
  await editor.pressSequentially("Second paragraph");
  const open=()=>page.getByRole("button",{name:"Layout",exact:true}).click({timeout:12000});
  await open();
  const dialog=page.getByRole("dialog",{name:"Layout"});
  await dialog.getByRole("button",{name:"Two columns from here"}).click();
  const paragraph=editor.locator("p").last();
  await expect(paragraph).toHaveAttribute("data-oc-flow","2");
  await dialog.getByRole("button",{name:"Styles & templates"}).click();
  await dialog.getByLabel("Template name").fill("Device");
  const saved=save();
  await dialog.getByRole("button",{name:"Save template"}).click();
  await expect(dialog.getByText("Device",{exact:true})).toBeVisible();
  expect((await saved).ok()).toBeTruthy();
  await page.keyboard.press("Escape");
  await expect(page.getByText("Second paragraph",{exact:true}).first()).toBeVisible();
  await page.reload();
  await expect(paragraph).toHaveAttribute("data-oc-flow","2");
  await open();
  await dialog.getByRole("button",{name:"Styles & templates"}).click();
  await expect(dialog.getByText("Device",{exact:true})).toBeVisible();
});

test("local tool switches keep the editor and the current lesson mounted", async ({ page }) => {
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const editor = await page.locator(".ProseMirror").first().elementHandle();
  // Studio resolves a newly created lesson id to its readable address.
  await expect(page).toHaveURL(url => url.pathname.startsWith("/studio/") && !url.searchParams.has("lesson"));
  const address = page.url();
  const panel = page.getByTestId("course-workbench-sidebar");
  const expand = page.getByRole("button", { name: /Expand right sidebar|Expand right column/ });
  if (!await panel.isVisible()) await expand.click();
  for (const name of ["Sources", "Models", "Voice", "Geometry", "History"]) {
    const tab = panel.getByRole("button", { name, exact: true });
    await tab.press("Enter");
    await expect(tab).toHaveAttribute("aria-pressed", "true");
    await expect(page).toHaveURL(address);
    expect(await editor!.evaluate(node => node.isConnected)).toBeTruthy();
  }
  await page.getByRole("button", { name: /Collapse right sidebar|Collapse right column/ }).click();
  await expect(panel).toBeHidden();
  await expand.click();
  await expect(panel.getByRole("button", { name: "History", exact: true })).toHaveAttribute("aria-pressed", "true");
});

test("private node comments and votes survive reopening in Studio", async ({ page }) => {
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const save = page.waitForResponse((r) => r.url().includes("/document/save") && r.request().method() === "POST");
  await page.locator(".ProseMirror").first().fill("A local lesson with feedback");
  expect((await save).ok()).toBeTruthy();
  async function history() {
    const expand = page.getByRole("button", {name: /Expand right sidebar|Expand right column/});
    const tab = page.getByRole("button", {name:"History", exact:true});
    await expect(tab.or(expand).first()).toBeVisible();
    if (!await tab.isVisible()) await expand.click();
    await tab.click();
  }
  await history();
  const rows = page.locator("[data-history-node-id]");
  const row = rows.filter({hasText: "Document edit"});
  const vote = (name: string) => row.getByRole("button", {name, exact:true});
  await expect(row).toBeVisible();
  await expect(rows.getByRole("button", {name: "More actions"})).toHaveCount(await rows.count());
  await expect(vote("Thumbs up")).toBeHidden();
  await row.scrollIntoViewIfNeeded();
  await vote("More actions").press("Enter");
  await expect(vote("Preview")).toBeFocused();
  // The editor can finish a pending scroll after History already has focus.
  await page.locator(".ProseMirror").first().dispatchEvent("scroll");
  await expect(vote("Preview")).toBeFocused({ timeout: 3000 });
  await expect(vote("Thumbs up")).toBeEnabled();
  await expect(row.locator("[data-history-count]")).toHaveCount(0);
  await page.keyboard.press("End");
  await expect(vote("Thumbs down")).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await expect(vote("Thumbs up")).toBeFocused();
  const nodeId = await row.getAttribute("data-history-node-id");
  const savedVote = page.waitForResponse(response =>
    response.request().method() === "PUT" && response.url().endsWith("/history/feedback/" + nodeId));
  await page.keyboard.press("Enter");
  expect((await savedVote).ok()).toBeTruthy();
  await expect(vote("Thumbs up")).toHaveAttribute("aria-pressed", "true");
  await expect(vote("Thumbs up").locator("[data-history-count]")).toHaveText("1");
  await vote("Thumbs down").click();
  await expect(vote("Thumbs up")).toHaveAttribute("aria-pressed", "false");
  await expect(vote("Thumbs down")).toHaveAttribute("aria-pressed", "true");
  await vote("Comments").click();
  const dialog = page.getByRole("dialog", {name: "Comments"});
  await dialog.getByRole("textbox").fill("This step needs an example.");
  await dialog.getByRole("button", {name: "Comment", exact:true}).click();
  await expect(dialog.getByText("This step needs an example.")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.reload();
  await history();
  await vote("More actions").click();
  await expect(vote("Comments").locator("[data-history-count]")).toHaveText("1");
  await expect(vote("Thumbs up").locator("[data-history-count]")).toHaveCount(0);
  await expect(vote("Thumbs down").locator("[data-history-count]")).toHaveText("1");
  await expect(vote("Thumbs down")).toHaveAttribute("aria-pressed", "true");
  await vote("Thumbs down").click();
  await expect(vote("Thumbs down")).toHaveAttribute("aria-pressed", "false");
  await vote("Comments").click();
  await expect(dialog.getByText("This step needs an example.")).toBeVisible();
  await page.keyboard.press("Escape");
  await rows.last().getByRole("button", { name: "More actions" }).click();
  await rows.last().getByRole("button", { name: "Comments" }).click();
  await expect(dialog.getByRole("textbox")).toBeVisible();
  await expect(dialog).not.toContainText("This step needs an example.");
});

test("chat and file activity expand to public steps without raw tool output", async ({ page }) => {
  await page.route("**/api/ai-models", async route => {
    const models = await (await route.fetch()).json();
    for (const option of models.text) option.enabled = true;
    await route.fulfill({ json: models });
  });
  await page.addInitScript(() => {
    const original = window.fetch;
    window.fetch = async (url, init) => {
      if (!String(url).split("?")[0].endsWith("/chat/stream")) return original(url, init);
      return new Response(new ReadableStream({
        start(controller) {
          const event = { id: "read", turn_id: "demo", label: "read_board", status: "running",
            stage: "execute_role", role: "OpenClass", created_at: new Date().toISOString(),
            metadata: { kind: "teaching_tool", tool: "read_board", detail: "Received 324 tokens" } };
          controller.enqueue(new TextEncoder().encode(`event: agent_activity\ndata: ${JSON.stringify(event)}\n\n`));
        },
      }), { headers: { "Content-Type": "text/event-stream" } });
    };
  });
  await page.goto("/studio");
  await openLocalCourses(page);
  await createLocalCourse(page);
  const now = new Date().toISOString();
  const source = { id: "notes", title: "Notes", file_name: "notes.pdf", mime_type: "application/pdf",
    source_type: "local_file", status: "ready", size_bytes: 120, structure_status: "ready",
    created_at: now, updated_at: now, metadata: { source_backend: "local", processing_mode: "ordinary",
      content_hash: "a".repeat(64), basic_read_status: "ready", original_read_ready: true },
    ingestion_job: { id: "job", status: "ready", phase_history: ["catalog_ready"], agent_activity: [{
      id: "step", label: "Pi tool completed", status: "completed", created_at: now,
      metadata: { kind: "pi_tool_result", tool: "pdf_page_image", source_range: { kind: "pdf_pages", start: 2, end: 2 }, output: "raw output" },
    }] } };
  await page.route("**/api/packages/*/sources", route => route.fulfill({ json: [source] }));
  await page.route("**/api/packages/*/sources/catalogs", route => route.fulfill({ json: { catalogs: [] } }));
  const sidebar = page.getByRole("button", { name: /Expand right sidebar|Expand right column/ });
  if (await sidebar.isVisible()) await sidebar.click();
  await page.getByRole("button", { name: "Sources", exact: true }).click();
  const file = page.locator("details[data-activity]").filter({ hasText: "Source activity" });
  await file.locator("summary").press("Enter");
  await expect(file.getByText("View original page · PDF p. 2")).toBeVisible();
  await expect(file).not.toContainText(/raw output|pdf_page_image/);
  await page.getByPlaceholder("Send a message to OpenClass...").fill("Explain the board.");
  await page.getByRole("button", { name: "Send message", exact: true }).click();
  const chat = page.locator("article details[data-activity]");
  await expect(chat.locator("summary")).toHaveText("Read the board");
  await chat.locator("summary").click();
  await expect(chat.getByRole("listitem")).toBeVisible();
  await expect(chat).not.toContainText(/324 tokens|read_board/);
});

test("an older keystroke returned by React never replaces newer typing", () => {
  const schema = new Schema({ nodes: { doc: { content: "text*" }, text: {} } });
  const paragraph = (text: string) => schema.node("doc", null, schema.text(text));
  const projection = new BoardProjection();
  const earlier = projection.json(paragraph("S"));
  const current = paragraph("Second paragraph");
  const latest = projection.json(current);
  expect(projection.matches(current, earlier)).toBe(true);
  expect(projection.matches(current, latest)).toBe(true);
  // A restored snapshot (including an object reused by undo) must still be applied.
  expect(projection.matches(current, earlier)).toBe(false);
  expect(projection.matches(current, paragraph("S").toJSON())).toBe(false);
});


test("marked derivatives and explicit code are displayed independently", async ({ page }) => {
  await page.setContent(markdownToChatHtml("Slope $f'(2)$. Price $14 or $20.\n\n\x60\x60\x60latex\n$$x^2$$\n\x60\x60\x60"));
  await expect(page.locator(".katex")).toHaveCount(1);
  await expect(page.locator("code")).toHaveText("$$x^2$$");
  await expect(page.locator("body")).toContainText("Price $14 or $20.");
});
test("interactive board examples keep live controls while appending content", async ({page}) => {
  await page.goto("/visual-lab?example=curve");
  const plot = page.locator("[data-composition=curve]");
  const slider = plot.getByRole("slider");
  await expect(slider).toHaveValue("1");
  await slider.press("Home");
  await page.getByRole("button", {name: "Append note"}).click();
  await expect(plot).toContainText("Note added");
  await expect(slider).toHaveValue("-2");
  await page.locator("[data-example=routes]").click();
  await page.getByText("Normal", {exact: true}).click();
  await expect(page.locator("[data-composition=routes] svg text").filter({hasText:"×"})).toHaveCount(0);
});

test("import a web energy composition and replay it offline after reopening", async ({page, context}) => {
  const file = process.env.OPENCLASS_COMPOSITION_EVIDENCE;
  test.skip(!file, "Run with the synthetic board exported from the web editor");
  await context.route("**/*", r => ["127.0.0.1","localhost"].includes(new URL(r.request().url()).hostname)
    ? r.continue() : r.abort());
  await page.goto("/studio");
  await openLocalCourses(page);
  await page.getByLabel("Import RIDOC file").setInputFiles(file!);
  const view = page.locator('.ProseMirror [data-type=interactive-visual-block]').first().frameLocator("iframe").frameLocator("iframe");
  const slider = view.getByRole("slider", {name:"Mass"});
  await expect(slider).toHaveValue("2");
  await slider.press("End");
  await expect(view.locator(".bp-metric")).toContainText("64");
  await page.reload();
  await expect(slider).toHaveValue("2");
  await expect(view.locator(".bp-metric")).toContainText("16");
});
test("reopen an Agent board with a revised curve, an animated wave and sparse tree", async ({ page, context }) => {
  const file = process.env.OPENCLASS_AGENT_BOARD_FIXTURE;
  test.skip(!file, "Needs the synthetic multi-turn Agent lesson");
  await context.route("**/*", r => ["127.0.0.1", "localhost"].includes(new URL(r.request().url()).hostname)
    ? r.continue() : r.abort());
  await page.goto("/studio");
  await openLocalCourses(page);
  await page.getByLabel("Import RIDOC file").setInputFiles(file!);
  const blocks = page.locator(".ProseMirror [data-type=interactive-visual-block]");
  await expect(blocks).toHaveCount(3);
  const inside = (i:number) => blocks.nth(i).frameLocator("iframe").first().frameLocator("iframe").first();
  const input = inside(0).getByRole("slider",{name:"a",exact:true});
  await expect(input).toHaveValue("0");
  await input.press("End");
  await expect(input).toHaveValue("2");
  await blocks.nth(1).scrollIntoViewIfNeeded();
  const wave = inside(1);
  await wave.getByRole("button",{name:/播放|Play/}).click();
  await expect.poll(async()=>Number(await wave.getByRole("slider").inputValue())).toBeGreaterThan(0);
  await wave.getByRole("button",{name:/暂停|Pause/}).click();
  await blocks.nth(2).scrollIntoViewIfNeeded();
  const centers = await inside(2).locator("svg text").evaluateAll(labels=>Object.fromEntries(labels.map(el=>[el.textContent,el.getBoundingClientRect().x])));
  expect(centers.B).toBeGreaterThan(centers.A);
  expect(centers.C).toBeLessThan(centers.B);
  await page.reload();
  await expect(blocks).toHaveCount(3);
  await expect(input).toHaveValue("0");
});
