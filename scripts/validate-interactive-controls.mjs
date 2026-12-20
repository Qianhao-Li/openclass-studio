import { visualSnapshot, sameVisual } from "./interactive-visual-snapshot.mjs";
import { boundedObservation, changedReadouts, dragRange, readoutState } from "./interactive-scene-evidence.mjs";

// A learning control may act only in one branch or phase of the frozen content model.
export async function validateControls({page, frame, spec, check, shot, pixelDifference}) {
  const interactions = [];
  const defaults = Object.fromEntries(spec.controls.map(c => [c.id, c.default]));
  async function set(control, value) {
    await frame.locator('[data-control="'+control.id+'"]').evaluate((input, {value, kind}) => {
      if (kind === "toggle") input.checked = value; else input.value = String(value);
      input.dispatchEvent(new Event("input", {bubbles:true}));
    }, {value, kind:control.kind});
  }
  async function seek(time) {
    if (spec.timeline) await frame.locator('[data-action="seek"]').evaluate((input, value) => {
      input.value = String(value); input.dispatchEvent(new Event("input", {bubbles:true}));
    }, time);
  }
  for (const control of spec.controls) {
    const probes = (spec.content_model?.probes || []).map(p => ({
      time:p.time, parameters:{...defaults, ...Object.fromEntries(p.parameters.map(s => [s.id,s.value]))}
    }));
    // Try alternate conditions first after the default context, then other times in the same branch.
    const changedOthers = p => spec.controls.filter(c => c.id !== control.id && p.parameters[c.id] !== c.default).length;
    probes.sort((a,b) => changedOthers(b) - changedOthers(a));
    const contexts = [{time:spec.timeline ? spec.timeline.duration*.5 : 0, parameters:defaults}, ...probes];
    const visited = new Set();
    let responsive = false;
    for (const context of contexts) {
      const identity = JSON.stringify(context);
      if (visited.has(identity)) continue;
      visited.add(identity);
      await frame.locator('[data-action="reset"]').click();
      for (const other of spec.controls) if (context.parameters[other.id] !== other.default)
        await set(other,context.parameters[other.id]);
      await seek(context.time);
      const before = await check(), baseline = context.parameters[control.id];
      const input = frame.locator('[data-control="'+control.id+'"]');
      if (!await input.isEnabled()) continue;
      const canvas = frame.locator("body > main > #oc-scene canvas").first();
      const hasCanvas = (spec.dimension === "3d" || spec.formula_plot) && await canvas.count() > 0;
      const variants = control.kind === "toggle" ? [!baseline] : control.kind === "range"
        ? [control.minimum,control.maximum] : [control.options[0],control.options.at(-1)];
      for (const value of [...new Set(variants)].filter(v => v !== baseline)) {
        const initialReadout = hasCanvas ? await readoutState(frame) : null;
        const initialCanvas = hasCanvas ? await canvas.screenshot({animations:"disabled"}) : null;
        let action;
        if (control.kind === "range") {
          await dragRange(page, input, value === control.maximum);
          action = "pointer_drag";
        } else if (control.kind === "toggle") {
          await input.click();
          action = "click";
        } else {
          await input.selectOption(String(value));
          action = "select_option";
        }
        const actual = await input.evaluate(el => el.type==="checkbox" ? el.checked : el.type==="range" ? el.valueAsNumber : el.value);
        if (actual === baseline) continue;
        await seek(context.time);
        const after = await check();
        if (!(control.observable in before) || !(control.observable in after))
          throw new Error("Control "+control.id+" must return the literal observation key "+JSON.stringify(control.observable));
        const changed = JSON.stringify(before[control.observable]) !== JSON.stringify(after[control.observable]);
        // An invariant observation needs no screenshots; move on to an applicable modeled context.
        const afterImage = changed ? await visualSnapshot(frame,shot) : null;
        const readout = initialReadout && changed ? await readoutState(frame) : null;
        const canvasDelta = initialCanvas && changed
          ? await pixelDifference(initialCanvas, await canvas.screenshot({animations:"disabled"}), 8) : null;
        await set(control,baseline); await seek(context.time);
        const restored = await check();
        if (JSON.stringify(restored) !== JSON.stringify(before))
          throw new Error("Control "+control.id+" cannot restore its baseline state");
        if (spec.formula_plot && !canvasDelta) continue;
        if (changed && !await sameVisual(await visualSnapshot(frame,shot),afterImage,pixelDifference)) {
          interactions.push({control_id:control.id, action, from:baseline, to:actual,
            observation_key:control.observable, before:boundedObservation(before[control.observable]),
            after:boundedObservation(after[control.observable]), time:context.time, scene_changed:true,
            ...(canvasDelta === null ? {} : {canvas_changed_fraction:canvasDelta}),
            ...changedReadouts(initialReadout,readout)});
          responsive = true;
          if (control.kind !== "range" || spec.dimension !== "3d") break;
        }
      }
      if (responsive) break;
    }
    if (!responsive) throw new Error("Control has no visible learning feedback: "+control.id);
  }
  return interactions;
}
