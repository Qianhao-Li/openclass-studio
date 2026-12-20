// These observations come from the rendered scene. They are sent to the reviewer
// with the numeric probes and kept out of the saved artifact.
export async function readoutState(frame) {
  return frame.locator("body > main > #oc-scene").evaluate(scene => {
    const canvas = scene.querySelector(":scope > .oc-space[data-oc-primary] canvas");
    const panel = scene.querySelector(":scope > .oc-space[data-oc-primary] + dl");
    if (!canvas || !panel) return null;
    const bounds = canvas.getBoundingClientRect(), box = panel.getBoundingClientRect();
    const visible = node => node.checkVisibility({checkOpacity:true, checkVisibilityCSS:true}) &&
      node.getBoundingClientRect().width > 0 && node.getBoundingClientRect().height > 0;
    const fields = [...panel.querySelectorAll(":scope > dt")].slice(0, 12).flatMap(term => {
      const value = term.nextElementSibling;
      return value?.tagName === "DD" && visible(term) && visible(value)
        ? [{label:term.innerText.trim().slice(0, 80), value:value.innerText.trim().slice(0, 160)}] : [];
    });
    const alongside = (box.left >= bounds.right - 1 || box.right <= bounds.left + 1) &&
      box.top < bounds.bottom && box.bottom > bounds.top;
    return {viewport_width:innerWidth, position:!visible(panel) || !fields.length ? "not_visible" :
      alongside ? "beside_canvas" : box.top >= bounds.bottom - 1 ? "below_canvas" : "other", fields};
  });
}

// The layout sample carries the full bounded readout once; individual gestures
// need only the visible fields that actually changed.
export function changedReadouts(before, after) {
  if (!before || !after) return {};
  const changed = (state, other) => ({
    position:state.position,
    fields:state.fields.filter((f,i) => f.label !== other.fields[i]?.label || f.value !== other.fields[i]?.value),
  });
  return {readout_before:changed(before,after), readout_after:changed(after,before)};
}

export function boundedObservation(value) {
  return JSON.stringify(value).length <= 1024 ? value : {omitted:"observation exceeds evidence budget"};
}

export async function dragRange(page, input, toMaximum) {
  await input.scrollIntoViewIfNeeded();
  const box = await input.boundingBox();
  if (!box || box.width < 3) throw new Error("Range control has no usable pointer target");
  const fraction = await input.evaluate(el => {
    const t = (el.valueAsNumber - Number(el.min)) / (Number(el.max) - Number(el.min));
    return {current:t, rtl:getComputedStyle(el).direction === "rtl"};
  });
  const x = t => box.x + 1 + (box.width - 2) * (fraction.rtl ? 1 - t : t);
  const y = box.y + box.height / 2;
  await page.mouse.move(x(fraction.current), y);
  await page.mouse.down();
  try {
    await page.mouse.move(x(toMaximum ? 1 : 0), y, {steps:6});
  } finally {
    await page.mouse.up();
  }
}

function orientationChanged(a, b) {
  return a.direction.some((v, i) => Math.abs(v - b.direction[i]) > 1e-5);
}

function zoomChanged(a, b) {
  return Math.abs(Math.log(b.distance / a.distance)) > 1e-5 || Math.abs(b.zoom - a.zoom) > 1e-5;
}

function samePose(a, b) {
  return !orientationChanged(a,b) && !zoomChanged(a,b) &&
    a.target.every((v,i) => Math.abs(v-b.target[i]) <= 1e-6 * Math.max(1,a.distance));
}

export async function checkCamera({page, frame, pixelDifference, spec}) {
  const canvas = frame.locator("body > main > #oc-scene canvas").first();
  if (!await canvas.count()) throw new Error("3D content needs an interactive canvas");
  const shot = () => canvas.screenshot({animations:"disabled"});
  const pose = () => canvas.evaluate(el => window.__openclassCameraPose?.(el) ?? null);
  const reset = frame.locator('[data-action="reset"]');
  await canvas.scrollIntoViewIfNeeded();
  const box = await canvas.boundingBox();
  if (!box) throw new Error("3D canvas is not visible");
  const before = await shot(), original = await pose(), x = box.x + box.width / 2, y = box.y + box.height / 2;
  if (spec.formula_plot && !original) throw new Error("The JSXGraph projection is unavailable");
  await page.mouse.move(x, y);
  await page.mouse.down();
  try {
    await page.mouse.move(x + 65, y + 25, {steps:8});
  } finally {
    await page.mouse.up();
  }
  const rotated = await shot(), orbitPose = await pose(), orbit = await pixelDifference(before, rotated, 8);
  if (!orbit || (original && (!orbitPose || !orientationChanged(original,orbitPose)))) throw new Error("3D view cannot be rotated");
  await page.mouse.move(x, y);
  await page.mouse.wheel(0, 200);
  // Wheel delivery can follow the first animation frame in a nested iframe.
  let zoomPose = null;
  for (let i = 0; i < 12; i++) {
    await frame.evaluate(() => new Promise(resolve => requestAnimationFrame(resolve)));
    zoomPose = await pose();
    if (!orbitPose || (zoomPose && zoomChanged(orbitPose,zoomPose))) break;
  }
  const zoom = await pixelDifference(rotated, await shot(), 8);
  if (!zoom || (orbitPose && (!zoomPose || !zoomChanged(orbitPose,zoomPose)))) throw new Error("3D view cannot be zoomed");
  const proof = {
    pointer_drag:{dx:65,dy:25,canvas_changed_fraction:orbit,from:original,to:orbitPose},
    mouse_wheel:{delta_y:200,canvas_changed_fraction:zoom,from:orbitPose,to:zoomPose},
  };
  const range = spec.controls.find(c => c.kind === "range");
  if (zoomPose && range) {
    const input = frame.locator('[data-control="'+range.id+'"]');
    const initial = await input.evaluate(el => el.valueAsNumber);
    if (await input.isEnabled()) {
      await dragRange(page, input, initial !== range.maximum);
      const actual = await input.evaluate(el => el.valueAsNumber);
      const next = await pose();
      proof.range_after_camera = {control_id:range.id, from:initial, to:actual,
        camera_pose_preserved:Boolean(next && samePose(zoomPose,next)), pose:next};
      if (spec.formula_plot && !proof.range_after_camera.camera_pose_preserved)
        throw new Error("Adjusting the plot parameter changed the selected view");
    }
  }
  await reset.click();
  const restored = await pose();
  if (original && (!restored || !samePose(original,restored))) throw new Error("Reset did not restore the original camera");
  return proof;
}
