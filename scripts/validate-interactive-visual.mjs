// A disposable browser gets only the artifact, never a profile, token or course data.
import { checkCamera, readoutState } from "./interactive-scene-evidence.mjs";
import { chromium } from "playwright";
import { validateContent } from "./validate-interactive-content.mjs";
import { validateControls } from "./validate-interactive-controls.mjs";
import { visualSnapshot, sameVisual } from "./interactive-visual-snapshot.mjs";
let input = "";
for await (const chunk of process.stdin) input += chunk;
const { html, spec, coverage = [] } = JSON.parse(input);
const browser = await chromium.launch({ headless: true, args:["--proxy-server=http://127.0.0.1:9",
  "--proxy-bypass-list=<-loopback>", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--disable-background-networking"] });
const context = await browser.newContext({ offline:true, viewport: { width: 900, height: 760 }, serviceWorkers: "block" });
let blocked = false;
await context.route("**/*", route => { blocked = true; return route.abort(); });
try {
  const page = await context.newPage();
  await page.setContent('<iframe sandbox="allow-scripts" style="width:900px;height:740px;border:0"></iframe>');
  await page.locator("iframe").evaluate((element, value) => { element.srcdoc = value; }, html);
  let frame;
  for (let attempt = 0; attempt < 80; attempt++) {
    for (const candidate of page.frames()) {
      if (await candidate.locator("#oc-scene").count()) { frame = candidate; break; }
    }
    if (frame) break;
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  if (!frame) throw new Error("Interactive runtime did not load");
  await frame.waitForFunction(() => window.__openclassState?.ready || window.__openclassState?.error, undefined, { timeout: 15000 });
  await frame.evaluate(async () => {
    await Promise.all([...document.images].filter(img=>img.src).map(img=>img.decode().catch(()=>undefined)));
  });
  // Element screenshots cannot paint outside a nested iframe's viewport.
  // Fit the bounded scene before comparing states, instead of comparing two
  // different scroll slices of a long but otherwise deterministic diagram.
  const height = await frame.evaluate(() => Math.min(4096, Math.max(740, Math.ceil(document.documentElement.scrollHeight)+32)));
  await page.locator("iframe").evaluate((element, value) => { element.style.height=value+"px"; }, height);
  await page.setViewportSize({width:920,height:height+24});
  await frame.evaluate(() => new Promise(resolve => requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  const state = () => frame.evaluate(() => window.__openclassState);
  const shot = async () => {
    await page.evaluate(() => window.scrollTo(0,0));
    await frame.evaluate(() => window.scrollTo(0,0));
    return frame.locator("body > main > #oc-scene").screenshot({ animations: "disabled" });
  };
  const pixelDifference = (left, right, tolerance, border=0) => page.evaluate(async ({left,right,tolerance,border})=>{
    const decode=async value=>createImageBitmap(new Blob([Uint8Array.from(atob(value),c=>c.charCodeAt(0))],{type:"image/png"}));
    const a=await decode(left),b=await decode(right),w=a.width,h=a.height;
    if(w!==b.width || h!==b.height){a.close();b.close();return 1;}
    const pixels=image=>{const canvas=new OffscreenCanvas(w,h),context=canvas.getContext("2d");context.drawImage(image,0,0,w,h);return context.getImageData(0,0,w,h).data;};
    const aa=pixels(a),bb=pixels(b);let changed=0,total=0;
    for(let y=border;y<h-border;y++)for(let x=border;x<w-border;x++){
      const i=(y*w+x)*4;total++;
      if(Math.max(Math.abs(aa[i]-bb[i]),Math.abs(aa[i+1]-bb[i+1]),
                  Math.abs(aa[i+2]-bb[i+2]),Math.abs(aa[i+3]-bb[i+3]))>tolerance)changed++;
    }
    a.close();b.close();return changed/Math.max(1,total);
  },{left:left.toString("base64"),right:right.toString("base64"),tolerance,border});
  const check = async () => {
    const value = await state();
    if (value.error) throw new Error(value.error);
    if (blocked) throw new Error("Interactive content attempted a network request");
    return value.observations;
  };
  const initialObservations=await check(), initialImage=await shot();
  await frame.locator('[data-action="reset"]').click();
  if (spec.kind === "process") {
    const seek = async progress => {
      await frame.locator('[data-action="seek"]').evaluate((element, progress) => {
        element.value=String(Number(element.max)*progress);
        element.dispatchEvent(new Event("input",{bubbles:true}));
      }, progress);
      const observations=await check();
      return {observations,...await visualSnapshot(frame,shot)};
    };
    const start=await seek(0), middle=await seek(.5);
    const end=await seek(1);
    const back=await seek(.5);
    // Repainting the same SVG can round a few raster channels differently.
    // Keep observations exact and reject every pixel beyond that small tolerance,
    // rather than allowing a changed-area fraction that could hide a small object.
    if(JSON.stringify(middle.observations)!==JSON.stringify(back.observations) ||
       !await sameVisual(middle,back,pixelDifference))
      throw new Error("Timeline cannot deterministically seek backward");
    // A periodic process can return to its initial picture at half/end time.
    const visiblyChanged = async sample => !await sameVisual(start,sample,pixelDifference);
    if(!(await visiblyChanged(middle)) && !(await visiblyChanged(end)) &&
       !(await visiblyChanged(await seek(Math.SQRT1_2))))
      throw new Error("Timeline has no visible process");
  } else if(await frame.locator('[data-action="seek"]').count()) throw new Error("State visualization unexpectedly has a timeline");
  await frame.locator('[data-action="reset"]').click();
  const controlEvidence = await validateControls({page, frame, spec, check, shot, pixelDifference});
  await frame.locator('[data-action="reset"]').click();
  const cameraEvidence = spec.dimension === "3d" ? await checkCamera({page, frame, pixelDifference, spec}) : null;
  const contentEvidence = await validateContent({frame, spec, coverage, check, shot, pixelDifference});
  const previewImage = await shot(), preview = previewImage.toString("base64");
  const restored=await check();
  if (JSON.stringify(restored)!==JSON.stringify(initialObservations))
    throw new Error("Reset did not restore the original conditions");
  contentEvidence.control_interactions = controlEvidence;
  // Ignore rasterization/focus-border noise while checking that the view resets.
  const near = await pixelDifference(initialImage,previewImage,32,3);
  if(near>.005) throw new Error("Reset did not restore the original view");
  if (cameraEvidence) {
    contentEvidence.camera_interactions = {...cameraEvidence, reset:{observations_restored:true, scene_changed_fraction:near}};
  }
  const wideReadout = cameraEvidence ? await readoutState(frame) : null;
  await page.locator("iframe").evaluate(element => { element.style.width="360px"; });
  if (wideReadout) contentEvidence.readout_layout = [wideReadout, await readoutState(frame)];
  const overflow = await frame.evaluate(() => [document.documentElement, document.querySelector("#oc-scene")]
    .some(element => element && element.scrollWidth > element.clientWidth + 4));
  if (blocked) throw new Error("Interactive content attempted a network request");
  process.stdout.write(JSON.stringify({preview_png:preview, layout_notes:overflow ? ["narrow_overflow"] : [], content_evidence:contentEvidence}));
} catch (error) {
  process.stdout.write(JSON.stringify({error:String(error.message || error)}));
  process.exitCode=1;
} finally { await browser.close(); }
