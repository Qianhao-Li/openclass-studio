// Exercise the model inputs inside the disposable preview frame, using the panel a reader sees.
export async function readParameterChanges(body, page) {
  const inputs = body.locator(
    "input[type=range],select,input[type=checkbox],input[type=radio]",
  );
  const result = [];
  const reading = () =>
    body.evaluate((root) => {
      const copy = root.cloneNode(true);
      copy
        .querySelectorAll(
          "label,input,select,button,script,style,[role=slider]",
        )
        .forEach((n) => n.remove());
      const text = copy.textContent.trim().slice(0, 2200);
      const geometry = [
        ...root.querySelectorAll(
          "svg path,svg polygon,svg line,svg rect,svg circle,canvas",
        ),
      ]
        .slice(0, 60)
        .map((n) =>
          n.tagName.toLowerCase() === "canvas"
            ? n.toDataURL()
            : [
                "d",
                "points",
                "x",
                "y",
                "x1",
                "y1",
                "x2",
                "y2",
                "width",
                "height",
                "cx",
                "cy",
                "r",
                "transform",
              ]
                .map((k) => n.getAttribute(k) || "")
                .join("/"),
        )
        .join("|");
      let hash = 0;
      for (let i = 0; i < geometry.length; i++)
        hash = (Math.imul(31, hash) + geometry.charCodeAt(i)) | 0;
      return { text, geometry: String(hash) };
    });
  const drawn = () =>
    body.evaluate(
      () =>
        new Promise((resolve) =>
          requestAnimationFrame(() => requestAnimationFrame(resolve)),
        ),
    );
  for (const input of await inputs.all()) {
    if (!(await input.isVisible()) || !(await input.isEnabled())) continue;
    const info = await input.evaluate((el) => ({
      value: el.value,
      name:
        el.getAttribute("aria-label") ||
        el.labels?.[0]?.textContent.trim() ||
        el.name ||
        el.id,
      type: el.type,
      checked: el.checked,
      groupValue:
        el.type === "radio" && el.name
          ? [
              ...(el.form?.elements ||
                el.ownerDocument.querySelectorAll("input[type=radio]")),
            ].find((o) => o.name === el.name && o.checked)?.value
          : null,
      fraction:
        (el.valueAsNumber - Number(el.min || 0)) /
        (Number(el.max || 100) - Number(el.min || 0)),
      other: el.options
        ? [...el.options].find((o) => !o.disabled && o.value !== el.value)
            ?.value
        : null,
    }));
    const before = await reading();
    if (info.type === "range") {
      const box = await input.boundingBox();
      if (!box || box.width < 12) continue;
      const y = box.y + box.height / 2,
        x = info.fraction > 0.5 ? 0.2 : 0.8;
      await page.mouse.move(
        box.x + box.width * Math.max(0.04, Math.min(0.96, info.fraction)),
        y,
      );
      await page.mouse.down();
      try {
        await page.mouse.move(box.x + box.width * x, y, { steps: 5 });
      } finally {
        await page.mouse.up();
      }
    } else if (
      info.type === "checkbox" ||
      (info.type === "radio" && !info.checked && info.groupValue != null)
    ) {
      await input.click();
    } else if (info.other != null) {
      await input.selectOption(info.other);
    } else continue;
    await drawn();
    const checked = info.type === "checkbox" || info.type === "radio";
    const from = checked ? info.checked : info.value;
    const to = checked ? await input.isChecked() : await input.inputValue();
    const after = await reading();
    if (
      to !== from &&
      (before.text !== after.text || before.geometry !== after.geometry)
    ) {
      result.push({
        name: info.name,
        action: checked
          ? "click"
          : info.type === "range"
            ? "pointer_drag"
            : "select_option",
        from,
        to,
        before: before.text,
        after: after.text,
        geometry_changed: before.geometry !== after.geometry,
      });
    }
    // Restore through the same input events before testing the next independent variable.
    if (info.type === "checkbox") await input.click();
    else if (info.type === "radio") {
      await input.evaluate(
        (el, previous) =>
          [...el.ownerDocument.querySelectorAll("input[type=radio]")]
            .find((other) => other.name === el.name && other.value === previous)
            ?.click(),
        info.groupValue,
      );
    } else
      await input.evaluate((el, value) => {
        Object.getOwnPropertyDescriptor(
          Object.getPrototypeOf(el),
          "value",
        ).set.call(el, value);
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
      }, info.value);
    await drawn();
  }
  return result;
}

// Reuse the actual inputs from the isolated preview. Single-variable probes restore
// defaults, so they cannot establish that several changes survive together.
export async function readCombinedInputs(body, gestures) {
  const sliders = body.locator(".oc-calculator input[type=range]");
  const count = await sliders.count();
  if (count < 2) return null;
  const supplied = new Map(gestures.map(g => [g.name, g.to]));
  const inputs = await sliders.all();
  const initial = await sliders.evaluateAll(nodes => nodes.map(el => ({
    label: el.getAttribute("aria-label"), value: el.value,
  })));
  const read = () => body.locator(".oc-calculator dl output").evaluateAll(nodes =>
    nodes.map(n => ({name: n.getAttribute("aria-label"), value: n.innerText})));
  const before = await read();
  const assignments = initial.map(i => supplied.get(i.label));
  if (assignments.some(x => typeof x !== "string")) return null;
  try {
    for (const [i, input] of inputs.entries()) await input.fill(assignments[i]);
    const actual = await sliders.evaluateAll(nodes => nodes.map(el => el.value));
    if (!actual.every((value, i) => value === assignments[i] && value !== initial[i].value)) return null;
    return { inputs: initial.map((row, i) => ({...row, to: actual[i]})), before, after: await read() };
  } finally {
    for (const [i, input] of inputs.entries()) await input.fill(initial[i].value);
  }
}

export async function readQuizFeedback(body) {
  const field = body.locator("form > fieldset").first();
  const submit = body.locator("form .oc-activity-actions button").first();
  if (await field.count() !== 1 || await body.locator("form > fieldset").count() !== 1 ||
      !await submit.count() || !await field.locator('input[type=radio]').count()) return null;
  const radios = field.locator('input[type=radio]');
  const retry = body.locator("form .oc-activity-actions button").nth(1);
  if (!await retry.count() || await radios.count() < 2 || await radios.count() > 6 ||
      !(await submit.isDisabled()) || await radios.evaluateAll(rs => rs.some(r => r.checked))) return null;
  const attempts = [];
  for (const [index, radio] of (await radios.all()).entries()) {
    await radio.check({timeout: 1000});
    await submit.click({timeout: 1000});
    const feedback = await field.locator(".oc-explanation").innerText({timeout: 1000});
    attempts.push({index, feedback});
    await retry.click({timeout: 1000});
    if (!(await submit.isDisabled()) || await radio.isChecked()) return null;
  }
  return attempts;
}
