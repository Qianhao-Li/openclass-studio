import { visualSnapshot, sameVisual } from "./interactive-visual-snapshot.mjs";
// Exercise the frozen subject model through the same controls and seek UI as a learner.
function matches(actual, expected, atol, rtol) {
  if (Array.isArray(expected)) return Array.isArray(actual) && actual.length === expected.length &&
    expected.every((value, i) => matches(actual[i], value, atol, rtol));
  if (typeof expected === "number") return typeof actual === "number" && Number.isFinite(actual) &&
    Math.abs(actual - expected) <= atol + rtol * Math.max(Math.abs(actual), Math.abs(expected));
  return actual === expected;
}

export async function validateContent({frame, spec, coverage, check, shot, pixelDifference}) {
  if (!spec.content_model) return {};
  const model = spec.content_model, bindings = new Map(coverage.map(b => [b.content_id, b]));
  const evidence = {probes: []}, snapshots = new Map();
  async function run(probe, reset = true) {
    if (reset) await frame.locator('[data-action="reset"]').click();
    const settings = spec.controls.map(control => ({id:control.id,
      value:probe.parameters.find(p=>p.id===control.id)?.value ?? control.default}));
    for (const setting of settings) {
      const control = spec.controls.find(c => c.id === setting.id);
      await frame.locator('[data-control="'+setting.id+'"]').evaluate((input, {value, kind}) => {
        if (kind === "toggle") input.checked = value; else input.value = String(value);
        input.dispatchEvent(new Event("input", {bubbles:true}));
      }, {value:setting.value, kind:control.kind});
    }
    if (spec.timeline) await frame.locator('[data-action="seek"]').evaluate((input, time) => {
      input.value = String(time); input.dispatchEvent(new Event("input", {bubbles:true}));
    }, probe.time);
    const observations = await check();
    if (model.stages.length && JSON.stringify([...(observations._stages || [])].sort()) !== JSON.stringify([...probe.active_stages].sort()))
      throw new Error("Content probe "+probe.id+": active stages do not match the modeled path");
    for (const expected of probe.expectations) {
      if (!matches(observations[expected.key], expected.value, expected.absolute_tolerance, expected.relative_tolerance))
        throw new Error("Content probe "+probe.id+": observation "+expected.key+" differs from its independent reference");
    }
    return observations;
  }
  for (const probe of model.probes) {
    const observations = await run(probe), visible = [];
    for (const ref of probe.covers) {
      const binding = bindings.get(ref);
      if (!binding) throw new Error("Missing visible content binding: "+ref);
      if (binding.observation_keys.some(key => !(key in observations)))
        throw new Error("Missing observations for visible content: "+ref);
      const views = await frame.locator("body > main > #oc-scene").locator(binding.selector).evaluateAll(nodes => nodes.map(node => {
        const box = node.getBoundingClientRect();
        let shown = box.width > 0 && box.height > 0;
        for (let el = node; el; el = el.parentElement) {
          const style = getComputedStyle(el);
          shown &&= style.display !== "none" && style.visibility !== "hidden" && Number(style.opacity) > 0;
        }
        return {shown, text:(node.textContent || "").trim().slice(0,500)};
      }));
      const shown = views.filter(v => v.shown);
      if (!shown.length) throw new Error("Content probe "+probe.id+": content "+ref+" has no visible representation");
      visible.push({content_id:ref, text:shown.map(v=>v.text).join(" ").slice(0,800)});
    }
    snapshots.set(probe.id, {observations,...await visualSnapshot(frame,shot)});
    // Keep execution evidence outside the artifact/history; only bounded learning observations are returned.
    const keys = new Set([...probe.expectations.map(e => e.key), "_stages",
      ...probe.covers.flatMap(ref => bindings.get(ref).observation_keys)]);
    const values = Object.fromEntries(Object.entries(observations).filter(([key]) => keys.has(key)));
    if (JSON.stringify(values).length > 16000) throw new Error("Content probe observations exceed the bounded evidence size");
    evidence.probes.push({id:probe.id, time:probe.time, parameters:probe.parameters, observations:values, visible});
  }
  // Revisiting each boundary/alternate scenario catches hidden state carried across controls or seek order.
  for (const probe of [...model.probes].reverse()) {
    const observations = await run(probe, false), previous = snapshots.get(probe.id);
    if (JSON.stringify(observations) !== JSON.stringify(previous.observations) ||
        !await sameVisual(previous,await visualSnapshot(frame,shot),pixelDifference))
      throw new Error("Content probe "+probe.id+": scenario replay changed the modeled state or picture");
  }
  await frame.locator('[data-action="reset"]').click();
  return evidence;
}
