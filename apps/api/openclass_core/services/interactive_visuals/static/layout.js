(() => {
  const root=document.querySelector('body > main > #oc-scene');
  const panel=document.querySelector('body > main > #oc-panel');
  if(!root || !panel) return;
  // Stored scenes use their original runtime. Format its snapped readout on the
  // declared decimal grid without changing the scene's parameters or endpoints.
  const decimalPlaces = value => {
    const [mantissa, exponent = "0"] = String(value).split("e");
    return Math.max(0, (mantissa.split(".")[1]?.length || 0) - Number(exponent));
  };
  const sliders = new Map(Array.from(panel.querySelectorAll('#oc-controls input[type=range]'), input => [input.dataset.control, input]));
  for (const c of window.__OC_CONFIG.spec.controls) {
    const input = sliders.get(c.id), output = input?.parentElement.querySelector('output');
    if (!output) continue;
    const places = Math.max(decimalPlaces(c.default), decimalPlaces(c.step));
    const unit = c.unit ? " " + c.unit : "";
    function formatReadout() {
      const text = output.value;
      const value = Number(unit && text.endsWith(unit) ? text.slice(0, -unit.length) : text);
      if (!Number.isFinite(value) || places > 100 || value === c.minimum || value === c.maximum || value === c.default) return;
      const label = String(Number(value.toFixed(places))) + unit;
      if (text !== label) output.value = label;
    }
    input.addEventListener('input', formatReadout);
    formatReadout();
  }
  let pending=false,lastHeight=0;
  function measure(){
    pending=false;
    const candidates=[...root.querySelectorAll('[data-oc-primary],svg,canvas')];
    const primary=candidates.find(node=>{const r=node.getBoundingClientRect();return r.width>=120 && r.height>=80;}) || root.firstElementChild || root;
    const box=primary.getBoundingClientRect(),scene=root.getBoundingClientRect();
    const wide=matchMedia('(min-width:960px)').matches;
    const controls=panel.querySelector('#oc-controls');
    panel.dataset.scrollable=String(panel.scrollHeight>panel.clientHeight+2 || controls.scrollHeight>controls.clientHeight+2);
    const offset=wide?Math.max(0,Math.round(box.top-scene.top)):0;
    if(panel.style.marginTop!==offset+'px')panel.style.marginTop=offset+'px';
    const readouts=root.querySelector(':scope > .oc-space[data-oc-primary] + dl');
    const sceneBottom=Math.max(box.bottom, readouts?.getBoundingClientRect().bottom || 0);
    const bottom=Math.max(sceneBottom+scrollY,wide?scene.top+scrollY+offset+panel.offsetHeight:0);
    const height=Math.max(280,Math.min(1000,Math.ceil(bottom+32)));
    if(Math.abs(height-lastHeight)>8){
      lastHeight=height;
      parent.postMessage({channel:window.__OC_CONFIG.channel,type:'layout',height},'*');
    }
  }
  const schedule=()=>{if(!pending){pending=true;requestAnimationFrame(measure);}};
  new ResizeObserver(schedule).observe(root);
  new ResizeObserver(schedule).observe(panel);
  new MutationObserver(schedule).observe(root,{childList:true,subtree:true,characterData:true});
  addEventListener('resize',schedule);
  // Offscreen exported iframes can have animation frames suspended before the reader scrolls to them.
  measure();
})();
