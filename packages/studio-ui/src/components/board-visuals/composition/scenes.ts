import type { Spec } from "@json-render/core";
import { part, bind, read, stack, row, note, title, example, eq, type Translation } from "./builder";

const line = (d: string, color = "red", weight = 6) => part("Path", { d, color, weight });
const label = (text: string, at: number[], size = 11) => part("Annotation", { text, at, size });
const arrow = (from: number[], to: number[]) =>
  part("Arrow", { from, to, color: "teal", head: 7, weight: 3 });
const current = (state: string, key: string) => ({ visible: eq(state, key) });
export function routes(t: Translation) {
  const caption = t(
    "理想化连通示意。绿色表示可能的绕行路径，不表示实际流量。",
    "Idealized connections. Green marks a possible path, not measured flow.",
    "Connexions idéalisées. Le vert indique un détour possible, sans mesure du débit.",
  );
  const names = [
    t("正常", "Normal", "Normal"),
    t("左侧堵塞", "Left blocked", "Gauche bloquée"),
    t("右侧堵塞", "Right blocked", "Droite bloquée"),
    t("后方堵塞", "Rear blocked", "Arrière bloqué"),
  ];
  const details = [
    t(
      "三条入口均通畅。沿红色线路观察它们怎样相连。",
      "All three inlets are open. Trace their connections.",
      "Les trois entrées sont ouvertes. Suivez les liaisons.",
    ),
    t(
      "左侧入口中断，观察右侧和后方到左侧的路径。",
      "Trace paths from the right and rear to the left.",
      "Suivre les voies venant de la droite et de l’arrière.",
    ),
    t(
      "右侧入口中断，观察左侧和后方到右侧的路径。",
      "Trace paths from the left and rear to the right.",
      "Suivre les voies venant de la gauche et de l’arrière.",
    ),
    t(
      "后方入口中断，观察左右两侧到下方的路径。",
      "Trace both side paths towards the lower junction.",
      "Suivre les deux voies vers la jonction inférieure.",
    ),
  ];
  const lines = ["M108 228 V125", "M320 228 V125", "M214 228 V178"];
  const branches: Spec["elements"] = {};
  const layers: string[] = [];
  for (const [i, id] of ["left", "right", "back"].entries()) {
    const x = [108, 320, 214][i];
    layers.push(id);
    branches[id] = part(
      "Layer",
      {},
      [id + "Off", id + "Path", id + "A", id + "B", id + "Mark"],
      current("mode", id),
    );
    branches[id + "Off"] = line(lines[i], "muted", 10);
    branches[id + "Path"] = line(
      [
        "M320 125 L300 77 257 54 171 54 128 77 108 125 M214 178 L122 155 108 125",
        "M108 125 L128 77 171 54 257 54 300 77 320 125 M214 178 L306 155 320 125",
        "M108 125 L122 155 214 178 306 155 320 125",
      ][i],
      "teal",
      6,
    );
    branches[id + "A"] =
      i === 2
        ? arrow([153, 163], [180, 169])
        : i === 1
          ? arrow([196, 54], [228, 54])
          : arrow([228, 54], [196, 54]);
    branches[id + "B"] =
      i === 2
        ? arrow([276, 163], [248, 170])
        : i === 1
          ? arrow([307, 154], [318, 130])
          : arrow([121, 154], [110, 130]);
    branches[id + "Mark"] = part("Pin", { at: [x, 207] });
  }
  const keys = ["normal", "left", "right", "back"];
  return example(
    "routes",
    t("路径切换", "Rerouting", "Changement de trajet"),
    caption,
    { mode: "right" },
    {
      root: stack(["title", "switch", "map", "legend", "detail", "note"]),
      title: title(t("大脑动脉环的容错机制", "The arterial circle", "Le cercle artériel")),
      switch: part("Choice", {
        label: t("情景", "Scenario", "Scénario"),
        value: bind("mode"),
        options: keys.map((id, i) => ({ id, label: names[i] })),
      }),
      map: part(
        "Plane",
        {
          width: 428,
          height: 262,
          label: t("三条入口与环形网络", "Three inlets and connecting ring", "Trois entrées et un anneau"),
        },
        ["outline", "ring", "inlets", "side", "center", "leftName", "rightName", "baseName", ...layers],
      ),
      outline: part("Path", {
        d: "M214 22 C80 -16 8 64 13 130 S87 243 164 216 Q194 213 214 192 Q239 218 280 219 C460 223 470 -15 258 16 Z",
        fill: "violet",
        color: "violet",
        alpha: 0.09,
      }),
      ring: line("M108 125 L128 77 171 54 257 54 300 77 320 125 306 155 214 178 122 155 Z"),
      inlets: line(lines.join(" "), "red", 10),
      side: line(
        "M108 125 L59 103 28 77 M59 103 L31 139 M320 125 L369 103 400 77 M369 103 L397 139 M171 54 L158 31 M257 54 L270 31 M122 155 L70 173 48 157 M70 173 L60 194 M306 155 L358 173 380 157 M358 173 L368 194",
      ),
      center: label(t("Willis 环", "Circle of Willis", "Cercle de Willis"), [214, 111], 15),
      leftName: label(t("左颈内动脉", "Left carotid", "Carotide gauche"), [108, 248]),
      rightName: label(t("右颈内动脉", "Right carotid", "Carotide droite"), [320, 248]),
      baseName: label(t("基底动脉", "Basilar", "Basilaire"), [214, 248]),
      ...branches,
      legend: part("Legend", {
        items: [
          { label: t("正常供血", "Supply", "Apport"), color: "red" },
          { label: t("代偿路径", "Detour", "Détour"), color: "teal" },
          { label: t("中断", "Blocked", "Interruption"), color: "muted" },
        ],
      }),
      detail: part(
        "Box",
        { color: "muted", pad: 11 },
        keys.map((k) => "info" + k),
      ),
      ...Object.fromEntries(
        keys.map((k, i) => ["info" + k, part("Text", { text: details[i] }, [], current("mode", k))]),
      ),
      note: note(caption),
    },
  );
}
export function curve(t: Translation) {
  const caption = t(
    "拖动 a 观察开口方向，调到 0 时图像变成水平直线。",
    "Move a through zero and watch the graph flatten.",
    "Déplacez a vers zéro pour obtenir une droite horizontale.",
  );
  return example(
    "curve",
    t("函数与参数", "Function explorer", "Fonction et paramètre"),
    caption,
    { a: 1 },
    {
      root: stack(["title", "formula", "plot", "parameter", "slider", "zero", "note", "reset"]),
      title: title(t("系数如何改变抛物线？", "How does the curve change?", "Comment varie la courbe ?")),
      formula: part("Math", { display: true, tex: "y=ax^2-1" }),
      plot: part("Plane", { label: "y = ax² − 1", width: 320, height: 200 }, [
        "grid",
        "xaxis",
        "yaxis",
        "curve",
        "point",
        "origin",
        "unit",
      ]),
      grid: part("Mesh", { w: 320, h: 200, columns: 16, rows: 10 }),
      xaxis: part("Axis", { from: [5, 100], to: [314, 100], caption: "x" }),
      yaxis: part("Axis", { from: [160, 196], to: [160, 5], caption: "y" }),
      curve: part("Curve", {
        formula: "a*x^2-1",
        parameters: { a: read("a") },
        x: [-4, 4],
        y: [-2.5, 2.5],
        width: 320,
        height: 200,
        weight: 2.6,
      }),
      point: part("Point", { at: [160, 140], color: "amber", r: 4 }),
      origin: label("0", [150, 112]),
      unit: label("1", [200, 112]),
      parameter: row(["name", "readout"]),
      name: part("Label", { text: t("二次项系数 a", "Coefficient a", "Coefficient a") }),
      readout: part("Value", { value: read("a") }),
      slider: part("Slider", { label: "a", min: -2, max: 2, step: 0.1, value: bind("a") }),
      zero: part("Badge", { text: "y = −1", color: "amber" }, [], { visible: eq("a", 0) }),
      note: note(caption),
      reset: part("Button", {
        label: t("恢复 a = 1", "Reset a = 1", "Rétablir a = 1"),
        value: bind("a"),
        next: 1,
      }),
    },
  );
}
export function lab(t: Translation) {
  const desc = t(
    "独立改变速度或质量，比较动能。",
    "Change speed or mass and compare kinetic energy.",
    "Comparer l’énergie en variant la masse ou la vitesse.",
  );
  const m = t("质量", "Mass", "Masse"),
    v = t("速度", "Speed", "Vitesse");
  return example(
    "energy",
    t("双参数计算", "Two inputs", "Deux paramètres"),
    desc,
    { m: 2, v: 4 },
    {
      root: stack(["title", "formula", "mass", "m", "speed", "v", "energy", "note"], 14),
      title: title(t("质量、速度与动能", "Mass, speed and energy", "Masse, vitesse et énergie")),
      formula: part("Math", { tex: "E=\\frac{1}{2}mv^2", display: true }),
      mass: row(["ml", "mv"]),
      ml: part("Label", { text: m }),
      mv: part("Value", { value: read("m"), unit: "kg" }),
      m: part("Slider", { label: m, min: 1, max: 8, step: 1, value: bind("m") }),
      speed: row(["vl", "vv"]),
      vl: part("Label", { text: v }),
      vv: part("Value", { value: read("v"), unit: "m/s" }),
      v: part("Slider", { label: v, min: 0, max: 12, step: 0.5, value: bind("v") }),
      energy: part("Metric", {
        label: t("动能", "Kinetic energy", "Énergie cinétique"),
        value: { $computed: "calculate", args: { formula: "m*v^2/2", m: read("m"), v: read("v") } },
        unit: "J",
      }),
      note: note(desc),
    },
  );
}
export function network(t: Translation) {
  const desc = t(
    "右侧子节点没有左孩子，空位保持在左边。",
    "The missing left child leaves an empty position.",
    "L’enfant gauche absent laisse sa place libre.",
  );
  const nodes = [
    [180, 24],
    [95, 90],
    [265, 90],
    [43, 161],
    [147, 161],
    [317, 161],
  ];
  return example(
    "tree",
    t("二叉树", "Binary tree", "Arbre binaire"),
    desc,
    { childrenVisible: true },
    {
      root: stack(["title", "map", "check", "desc"]),
      title: title(t("左右子节点", "Left and right children", "Enfants gauche et droit")),
      map: part("Plane", { width: 360, height: 190, label: desc }, ["top", "lower"]),
      check: part("Check", {
        value: bind("childrenVisible"),
        label: t("显示第三层", "Show third level", "Afficher le troisième niveau"),
      }),
      top: part("Layer", {}, ["e1", "e2", "n0", "n1", "n2"]),
      lower: part("Layer", {}, ["e3", "e4", "e5", "n3", "n4", "n5"], {
        visible: eq("childrenVisible", true),
      }),
      ...Object.fromEntries(
        nodes.map((at, i) => [
          "n" + i,
          part("Node", { at, label: "ABCDEF"[i], color: i === 0 ? "teal" : "blue", radius: 18 }),
        ]),
      ),
      ...Object.fromEntries(
        [0, 0, 1, 1, 2].map((from, i) => [
          "e" + (i + 1),
          part("Edge", { from: nodes[from], to: nodes[i + 1], trim: 19, directed: true, color: "muted" }),
        ]),
      ),
      desc: note(desc),
    },
  );
}
export function wave(t: Translation) {
  const caption = t(
    "播放速率只改变演示时钟。",
    "Playback speed changes the clock only.",
    "La vitesse de lecture règle uniquement l’horloge.",
  );
  const name = t("行波", "Traveling wave", "Onde progressive");
  return example(
    "wave",
    name,
    caption,
    {},
    {
      root: stack(["title", "formula", "motion", "note"]),
      title: title(name),
      formula: part("Math", { tex: "y=\\sin(x-\\pi t/2)", display: true }),
      motion: part("Wave", {
        label: name,
        duration: 4,
        formula: "sin(x-pi*t/2)",
        x: [0, 12.57],
        y: [-1.6, 1.6],
        labels: {
          play: t("播放", "Play", "Lire"),
          pause: t("暂停", "Pause", "Pause"),
          speed: t("速度", "Speed", "Vitesse"),
          reset: t("复位", "Reset", "Réinitialiser"),
          seek: t("进度", "Progress", "Progression"),
        },
      }),
      note: note(caption),
    },
  );
}
