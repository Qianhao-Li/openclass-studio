(() => {
  "use strict";
  const freeze = value => {
    if (value && typeof value === "object") { Object.values(value).forEach(freeze); Object.freeze(value); }
    return value;
  };
  const spec = freeze(window.__OC_CONFIG.spec), images = freeze(window.__OC_CONFIG.images);
  const root = document.getElementById("oc-scene");
  const status = document.getElementById("oc-status");
  const parameters = Object.fromEntries(spec.controls.map(c => [c.id, c.default]));
  let render, resetScene, formulaCameraPose, time = 0, playing = false, speed = 1, last = 0, frame = 0;
  let seekInput, timeOutput, playButton, speedInput, stageInput;
  let stageDivisions = 1;
  const contentModel=spec.content_model;
  const modelStages=new Map((contentModel?.stages || []).map(s=>[s.id,s]));
  let currentStage;
  const initial = JSON.stringify(parameters), duration = spec.timeline?.duration || 1;
  const playbackSeconds = spec.timeline?.mode === "stage" ? 12 : Math.max(4, Math.min(45, duration));
  const views = new Map();
  const cameraReaders = new WeakMap();
  Object.defineProperty(window, "__openclassCameraPose", {
    value: canvas => cameraReaders.get(canvas)?.() ?? formulaCameraPose?.(canvas) ?? null
  });
  function threeView(mount, options={}) {
    const T=window.OpenClassThree;
    if(!T || !mount || !(mount===root || root.contains(mount))) throw new Error("A 3D view needs a mount in the scene");
    if(views.has(mount)) return views.get(mount);
    const scene=new T.Scene(), camera=new T.PerspectiveCamera(40,1,.01,10000);
    camera.position.fromArray(options.position || [6,4,7]);
    if(options.up) camera.up.fromArray(options.up);
    const renderer=new T.WebGLRenderer({antialias:true,alpha:true});
    renderer.setPixelRatio(Math.min(2,window.devicePixelRatio||1));
    renderer.domElement.style.cssText="display:block;width:100%;height:100%;touch-action:none";
    mount.append(renderer.domElement);
    const controls=new T.OrbitControls(camera,renderer.domElement);
    controls.target.fromArray(options.target || [0,0,0]);controls.update();controls.saveState();
    let lastWidth=0,lastHeight=0;
    const draw=()=>{
      const width=Math.max(1,mount.clientWidth),height=Math.max(1,mount.clientHeight);
      if(width!==lastWidth || height!==lastHeight){renderer.setSize(width,height,false);camera.aspect=width/height;
        camera.updateProjectionMatrix();lastWidth=width;lastHeight=height;}
      renderer.render(scene,camera);
    };
    let gestureActive = false, readerAdjusted = false;
    controls.addEventListener("start", () => { gestureActive = true; });
    controls.addEventListener("end", () => { gestureActive = false; });
    controls.addEventListener("change", () => {
      if (gestureActive) readerAdjusted = true;
      draw();
    });
    cameraReaders.set(renderer.domElement, () => ({
      position:camera.position.toArray(), target:controls.target.toArray(), zoom:camera.zoom,
      distance:camera.position.distanceTo(controls.target),
      direction:camera.position.clone().sub(controls.target).normalize().toArray(),
    }));
    const fit=()=>{
      scene.updateMatrixWorld(true);
      const bounds=new T.Box3();
      for(const item of scene.children) if(item.visible) bounds.expandByObject(item);
      if(bounds.isEmpty()) return;
      const sphere=bounds.getBoundingSphere(new T.Sphere()),direction=camera.position.clone().sub(controls.target).normalize();
      if(!direction.lengthSq()) direction.set(1,1,1).normalize();
      const half=Math.min(camera.fov*Math.PI/360,Math.atan(Math.tan(camera.fov*Math.PI/360)*camera.aspect));
      const distance=Math.max(1e-6,sphere.radius)*1.12/Math.sin(half);
      controls.target.copy(sphere.center);camera.position.copy(sphere.center).addScaledVector(direction,distance);
      camera.near=Math.max(1e-9,distance/5000);camera.far=Math.max(1,distance*100);camera.updateProjectionMatrix();controls.update();
    };
    const view={scene,camera,renderer,controls,draw,fit,
      fitAutomatic(){ if (!readerAdjusted) fit(); },
      resetCamera(){ readerAdjusted = false; controls.reset(); },
      ...openClassScenePrimitives(T,scene)};
    views.set(mount,view);return view;
  }
  const state = {ready:false, error:"", observations:{}, time:0, renders:0};
  Object.defineProperty(window, "__openclassState", {value:state});
  document.getElementById("oc-title").textContent = spec.title;
  document.getElementById("oc-notes").textContent = [spec.description, ...spec.assumptions].join("\n");
  if(contentModel) {
    const notes=document.getElementById("oc-notes"), modelLines=[contentModel.scope];
    for(const item of contentModel.elements) modelLines.push(item.label+": "+item.description+"\n"+item.rule);
    for(const stage of contentModel.stages) modelLines.push(stage.label+": "+stage.initial_state+" → "+stage.evolution+" → "+stage.exit_condition);
    for(const edge of contentModel.transitions) modelLines.push(modelStages.get(edge.from_stage).label+" → "+modelStages.get(edge.to_stage).label+": "+edge.condition+"; "+edge.handoff);
    if(contentModel.termination) modelLines.push(contentModel.termination);
    modelLines.push(...contentModel.limitations);
    notes.textContent+="\n\n"+modelLines.join("\n\n");
  }
  function fail(error) {
    playing = false;
    state.error = String(error?.message || error);
    status.textContent = state.error; status.dataset.error = "true";
    parent.postMessage({channel:window.__OC_CONFIG.channel,type:"error",message:state.error},"*");
  }
  window.addEventListener("error", event => fail(event.error || event.message));
  window.addEventListener("unhandledrejection", event => fail(event.reason));
  window.addEventListener("securitypolicyviolation", event => fail("Blocked resource: "+event.violatedDirective));
  function random(index) {
    let x = (spec.seed ^ Math.imul(index + 1, 0x45d9f3b)) >>> 0;
    x = Math.imul(x ^ (x >>> 16), 0x45d9f3b) >>> 0;
    return ((x ^ (x >>> 16)) >>> 0) / 4294967296;
  }
  const rangeInputs = new Map();
  let drawing = false;

  function changeRange(input, value) {
    if (drawing || !input || input.disabled || !Number.isFinite(value)) return false;
    const bounded = Math.max(Number(input.min), Math.min(Number(input.max), value));
    if (input.valueAsNumber !== bounded) {
      input.value = String(bounded);
      input.dispatchEvent(new Event("input"));
    }
    return true;
  }
  function draw() {
    if (!render) return;
    const recovering = Boolean(state.error);
    drawing = true;
    try {
      const observations = render({
        root, time, progress:time/duration, parameters:{...parameters},
        setParameter: (id, value) => changeRange(rangeInputs.get(id), value),
        seek: value => changeRange(seekInput, value),
        seed:spec.seed, random, images, threeView,
        THREE:window.OpenClassThree, OrbitControls:window.OpenClassThree?.OrbitControls
      });
      if (!observations || typeof observations !== "object" || observations.then)
        throw new Error("render must synchronously return observable values");
      JSON.stringify(observations, (_key, value) => {
        if (typeof value === "number" && !Number.isFinite(value)) throw new Error("Observation is not finite");
        return value;
      });
      if(modelStages.size) {
        if(!Array.isArray(observations._stages) || !observations._stages.length ||
           observations._stages.some(id=>!modelStages.has(id))) throw new Error("The process must report its modeled active stages");
        if(currentStage) currentStage.textContent=observations._stages.map(id=>modelStages.get(id).label).join(" · ");
      }
      state.observations = JSON.parse(JSON.stringify(observations));
      state.error = ""; status.textContent = ""; delete status.dataset.error;
      state.time = time; state.renders++;
      if (seekInput) seekInput.value = String(time);
      if (stageInput) stageInput.selectedIndex = Math.min(stageInput.options.length-1, Math.floor(time/duration*stageDivisions+1e-9));
      if (timeOutput) timeOutput.textContent = spec.timeline.mode === "stage"
        ? Math.round(time/duration*100) + "% · 示意进度 / Stage progress"
        : Number(time.toPrecision(5)) + " " + spec.timeline.unit;
      if (!state.ready || recovering) parent.postMessage({channel:window.__OC_CONFIG.channel,type:"ready"},"*");
      state.ready = true;
    } catch(error) { fail(error); }
    finally { drawing = false; }
  }
  function stop() {
    playing = false; cancelAnimationFrame(frame);
    if (playButton) playButton.textContent = "播放 / Play";
  }
  function tick(stamp) {
    if (!playing) return;
    time = Math.min(duration, time + Math.min((stamp-last)/1000, .1)*speed*duration/playbackSeconds);
    last=stamp; draw();
    if(time>=duration || state.error) stop();
    else frame=requestAnimationFrame(tick);
  }
  const controls = document.getElementById("oc-controls");
  for (const control of spec.controls) {
    const label=document.createElement("label"), text=document.createElement("span");
    text.textContent=control.label; label.append(text);
    const input=document.createElement(control.kind==="select"?"select":"input");
    input.dataset.control=control.id; input.setAttribute("aria-label",control.label);
    if(control.kind==="range") {
      // Native decimal step validation can make endpoints such as pi unreachable.
      // Preserve exact defaults/endpoints and apply the declared stride ourselves.
      rangeInputs.set(control.id, input);
      input.type="range"; input.min=control.minimum; input.max=control.maximum; input.step="any"; input.value=control.default;
    } else if(control.kind==="toggle") {
      input.type="checkbox"; input.checked=control.default;
    } else for(const choice of control.options) {
      const option=document.createElement("option");option.value=choice;option.textContent=choice;input.append(option);
      input.value=control.default;
    }
    const output=document.createElement("output");
    const update=()=>{output.textContent=String(parameters[control.id])+(control.unit?" "+control.unit:"");};
    input.addEventListener("input",()=>{
      let value=control.kind==="toggle"?input.checked:control.kind==="range"?Number(input.value):input.value;
      if(control.kind==="range" && value>control.minimum && value<control.maximum)
        value=Math.max(control.minimum,Math.min(control.maximum,control.default+Math.round((value-control.default)/control.step)*control.step));
      parameters[control.id]=value;
      if(control.kind==="range") input.value=String(value);
      stop();update();draw();
    });
    if(control.kind==="range") input.addEventListener("keydown",event=>{
      const delta={ArrowLeft:-1,ArrowDown:-1,ArrowRight:1,ArrowUp:1,PageDown:-10,PageUp:10}[event.key];
      if(delta===undefined && !["Home","End"].includes(event.key)) return;
      event.preventDefault();
      input.value=String(event.key==="Home"?control.minimum:event.key==="End"?control.maximum:
        Math.max(control.minimum,Math.min(control.maximum,parameters[control.id]+delta*control.step)));
      input.dispatchEvent(new Event("input"));
    });
    update();label.append(input,output);controls.append(label);
  }
  function reset() {
    stop(); time=0; speed=1; if(speedInput) speedInput.value="1"; Object.assign(parameters,JSON.parse(initial));
    for(const control of spec.controls) {
      const input=controls.querySelector('[data-control="'+control.id+'"]');
      if(control.kind==="toggle") input.checked=control.default; else input.value=control.default;
      input.parentElement.querySelector("output").textContent=String(control.default)+(control.unit?" "+control.unit:"");
    }
    for(const view of views.values()) view.resetCamera();
    if(resetScene) resetScene();draw();
  }
  const bar=document.getElementById("oc-timeline");
  if(modelStages.size) {
    currentStage=document.createElement("output");currentStage.dataset.currentStage="true";
    currentStage.setAttribute("aria-label","当前阶段 / Current stage");bar.append(currentStage);
  }
  if(spec.kind==="process") {
    playButton=document.createElement("button");playButton.textContent="播放 / Play";playButton.dataset.action="play";
    playButton.addEventListener("click",()=>{
      if(playing){stop();return;} if(time>=duration)time=0;
      playing=true;playButton.textContent="暂停 / Pause";last=performance.now();frame=requestAnimationFrame(tick);
    });
    seekInput=document.createElement("input");seekInput.type="range";seekInput.min="0";seekInput.max=duration;
    seekInput.step="any";seekInput.value="0";seekInput.dataset.action="seek";seekInput.setAttribute("aria-label","时间轴 / Timeline");
    seekInput.addEventListener("input",()=>{stop();time=Number(seekInput.value);draw();});
    const rate=speedInput=document.createElement("select");rate.setAttribute("aria-label","播放速度 / Speed");rate.dataset.action="speed";
    for(const value of [.25,.5,1,2,4]){const option=document.createElement("option");option.value=value;option.textContent=value+"×";rate.append(option);}
    rate.value="1";rate.addEventListener("change",()=>{speed=Number(rate.value);});
    timeOutput=document.createElement("output");bar.append(playButton,seekInput,rate,timeOutput);
    const timing=document.createElement("small"); timing.textContent="1× 演示时长 / Playback: "+Number(playbackSeconds.toPrecision(4))+" s"; bar.append(timing);
    if(spec.timeline.stages?.length) {
      const stages=stageInput=document.createElement("select");stages.setAttribute("aria-label","阶段 / Stage");
      spec.timeline.stages.forEach((name,index)=>{const option=document.createElement("option");option.value=index;option.textContent=name;stages.append(option);});
      stageDivisions=spec.timeline.mode==="stage"?stages.options.length:Math.max(1,stages.options.length-1);
      stages.addEventListener("change",()=>{stop();time=Number(stages.value)*duration/stageDivisions;draw();});bar.append(stages);
    }
  }
  const resetButton=document.createElement("button");resetButton.textContent="复位 / Reset";resetButton.dataset.action="reset";resetButton.addEventListener("click",reset);bar.append(resetButton);
  Object.defineProperty(window,"OpenClassVisual",{value:Object.freeze({
    images,
    register(implementation) {
      if(render || typeof implementation.render!=="function") throw new Error("Register exactly one render function");
      if (spec.formula_plot) formulaCameraPose = implementation.cameraPose;
      render=implementation.render;resetScene=implementation.reset;draw();
    }
  })});
  document.addEventListener("visibilitychange",()=>{if(document.hidden)stop();});
  window.addEventListener("resize",draw);
})();
