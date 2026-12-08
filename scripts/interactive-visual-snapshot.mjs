import { createHash } from "node:crypto";

// Equal vector markup, computed styles and layout provide a second check for browser raster noise.
// Canvas and raster media need pixel comparison: their drawing state is not described by DOM geometry.
export async function vectorFingerprint(frame) {
  const value = await frame.evaluate(() => {
    const root = document.querySelector("body > main > #oc-scene");
    if (!root || document.fonts.status !== "loaded" || root.querySelector("canvas,img,image,video,object,embed,foreignObject")) return null;
    const elements = [root,...root.querySelectorAll("*")];
    if (elements.length > 2000) return null;
    const styles = [], interned = new Map();
    const intern = style => {
      const text = Array.from(style, key => key+":"+style.getPropertyValue(key)).join(";");
      if (!interned.has(text)) { interned.set(text,styles.length); styles.push(text); }
      return interned.get(text);
    };
    const nodes = [];
    for (const element of elements) {
      const style = getComputedStyle(element), box = element.getBoundingClientRect();
      if (style.filter !== "none" || style.backdropFilter !== "none" || style.mixBlendMode !== "normal" || style.backgroundImage !== "none") return null;
      const pseudo = ["::before","::after"].map(name => {
        const computed = getComputedStyle(element,name);
        return ["none","normal"].includes(computed.content) ? null : intern(computed);
      });
      nodes.push([box.x,box.y,box.width,box.height,element.scrollLeft,element.scrollTop,intern(style),...pseudo]);
    }
    return JSON.stringify({html:root.outerHTML,nodes,styles,
      viewport:[innerWidth,innerHeight,scrollX,scrollY,devicePixelRatio]});
  });
  return value === null ? null : createHash("sha256").update(value).digest("hex");
}

export async function visualSnapshot(frame, shot) {
  const image = await shot();
  return {image,vector:await vectorFingerprint(frame)};
}

export async function sameVisual(left,right,pixelDifference) {
  if (left.image.readUInt32BE(16) !== right.image.readUInt32BE(16) || left.image.readUInt32BE(20) !== right.image.readUInt32BE(20)) return false;
  if (await pixelDifference(left.image,right.image,8) === 0) return true;
  return left.vector !== null && left.vector === right.vector;
}
