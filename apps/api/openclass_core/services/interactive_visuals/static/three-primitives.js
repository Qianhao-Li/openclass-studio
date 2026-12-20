// Keyed geometry keeps camera and object identity stable while readers seek.
function openClassScenePrimitives(T, scene) {
  const objects = new Map();
  const vector = (p) => {
    if (!Array.isArray(p) || p.length !== 3 || !p.every(Number.isFinite)) throw new Error("Expected a finite XYZ triple");
    return new T.Vector3(...p);
  };
  const object = (kind, key, create) => {
    const id = kind + ":" + key;
    if (!objects.has(id)) { const item=create(); scene.add(item); objects.set(id,item); }
    const item=objects.get(id); item.visible=true; return item;
  };
  return {
    begin() { for (const item of objects.values()) item.visible=false; },
    point(key, xyz, color, radius=.1) {
      const item=object("point",key,()=>new T.Mesh(new T.SphereGeometry(1,18,12),new T.MeshBasicMaterial()));
      item.position.copy(vector(xyz));item.material.color.set(color);item.scale.setScalar(Math.max(0,radius));return item;
    },
    line(key, points, color, opacity=1) {
      const item=object("line",key,()=>new T.Line(new T.BufferGeometry(),new T.LineBasicMaterial({transparent:true})));
      if(points.length<2){item.visible=false;return item;}
      const values=new Float32Array(points.length*3);points.forEach((p,i)=>vector(p).toArray(values,i*3));
      const attr=item.geometry.getAttribute("position");
      if (!attr || attr.array.length!==values.length) {
        item.geometry.dispose();item.geometry=new T.BufferGeometry();item.geometry.setAttribute("position",new T.BufferAttribute(values,3));
      } else { attr.array.set(values);attr.needsUpdate=true; }
      item.geometry.computeBoundingSphere();item.geometry.computeBoundingBox();item.material.color.set(color);item.material.opacity=opacity;return item;
    },
    arrow(key, xyz, delta, color) {
      const item=object("arrow",key,()=>new T.ArrowHelper());const direction=vector(delta),length=direction.length();
      item.visible=length>0;if(item.visible){item.position.copy(vector(xyz));item.setDirection(direction.normalize());
        item.setLength(length,length*.19,length*.09);item.setColor(new T.Color(color));}return item;
    },
    label(key, xyz, text, color="#263d50", height=.22) {
      const item=object("label",key,()=>new T.Sprite(new T.SpriteMaterial({transparent:true,depthTest:false})));
      const content=String(text), signature=JSON.stringify([content,color]);
      if(item.userData.signature!==signature){
        const canvas=document.createElement("canvas"),ctx=canvas.getContext("2d");ctx.font="36px sans-serif";
        canvas.width=Math.max(8,Math.min(2048,Math.ceil(ctx.measureText(content).width)+8));canvas.height=52;
        ctx.font="36px sans-serif";ctx.fillStyle=color;ctx.textBaseline="middle";ctx.fillText(content,4,26);
        item.material.map?.dispose();item.material.map=new T.CanvasTexture(canvas);item.material.needsUpdate=true;
        item.userData.ratio=canvas.width/canvas.height;item.userData.signature=signature;item.renderOrder=5;
      }
      item.position.copy(vector(xyz));item.scale.set(height*item.userData.ratio,height,1);return item;
    }
  };
}
