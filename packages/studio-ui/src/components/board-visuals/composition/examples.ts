import {
  part,
  read,
  repeat,
  item,
  stack,
  row,
  note,
  title,
  example,
  translateFor,
  type Language,
  type Translation,
} from "./builder";
import { routes, curve, lab, network, wave } from "./scenes";
function objectives(t: Translation) {
  const targets = [
    t("信息处理能力", "Processing capacity", "Capacité de traitement"),
    t("故障容忍能力", "Fault tolerance", "Tolérance aux pannes"),
    t("组织修复能力", "Repair capacity", "Capacité de réparation"),
    t("日常能量消耗", "Energy use", "Consommation d’énergie"),
    t("占用空间", "Space required", "Espace occupé"),
    t("发育与维护成本", "Growth and upkeep", "Croissance et entretien"),
  ];
  return example(
    "objectives",
    t("多目标优化", "Multiple objectives", "Objectifs multiples"),
    t(
      "看清同一变量下需要增大和减小的目标。",
      "Read opposite objectives for the same variable.",
      "Comparer les objectifs pour une même variable.",
    ),
    { rows: targets.map((text, i) => ({ id: "goal" + i, text, op: i < 3 ? "max" : "min" })) },
    {
      root: stack(["title", "lead", "objectives", "footer"], 16),
      title: title(t("鲁棒性与成本", "Robustness and cost", "Robustesse et coût")),
      lead: part("Text", {
        text: t(
          "设 s 表示一种结构，同时考虑下面六个目标。",
          "Let s describe a structure. Consider these six goals.",
          "Soit s une structure. Considérons ces six objectifs.",
        ),
      }),
      objectives: part("Stack", { align: "center" }, ["group"]),
      group: part("Stack", { gap: 13 }, ["goal"], { repeat: repeat("rows") }),
      goal: part("Row", { gap: 22 }, ["op", "text"]),
      op: part("Op", { name: item("op"), lower: "s" }),
      text: part("Label", { text: item("text") }),
      footer: note(
        t(
          "这些目标可能相互冲突。改变结构后，需要同时考察收益和代价。",
          "The objectives may compete. Consider benefits and costs together.",
          "Ces objectifs peuvent être en conflit. Comparer les bénéfices et les coûts.",
        ),
      ),
    },
  );
}
function ratings(t: Translation) {
  const rows = [
    [
      t("日常血压波动", "Blood pressure variation", "Variation de pression"),
      5,
      t("较强", "Higher", "Élevée"),
      "teal",
      t("脑血流自动调节", "Autoregulation", "Autorégulation"),
    ],
    [
      t("局部用脑需求变化", "Local demand", "Besoins locaux"),
      5,
      t("较强", "Higher", "Élevée"),
      "teal",
      t("神经血管耦联", "Neurovascular coupling", "Couplage neurovasculaire"),
    ],
    [
      t("部分供血路径堵塞", "A supply route is blocked", "Voie bloquée"),
      3,
      t("因人而异", "Varies", "Variable"),
      "amber",
      t("动脉环和侧支循环", "Arterial ring and collateral routes", "Anneau et voies collatérales"),
    ],
    [
      t("关键穿支动脉堵塞", "Perforating vessel blocked", "Artère perforante bloquée"),
      2,
      t("较弱", "Lower", "Faible"),
      "amber",
      t("局部路径有限", "Limited local paths", "Peu de voies locales"),
    ],
    [
      t("严重缺氧时持续生存", "Tolerance to oxygen loss", "Tolérance au manque d’oxygène"),
      1,
      t("很弱", "Very low", "Très faible"),
      "red",
      t("能量储备有限", "Limited energy reserve", "Réserves limitées"),
    ],
    [
      t("神经元原位重建", "Cell replacement", "Remplacement cellulaire"),
      1,
      t("很弱", "Very low", "Très faible"),
      "red",
      t("再生受限", "Limited regeneration", "Régénération limitée"),
    ],
    [
      t("损伤后的功能重组", "Functional reorganization", "Réorganisation fonctionnelle"),
      3,
      t("有一定能力", "Partial", "Partielle"),
      "amber",
      t("依靠幸存网络与可塑性", "Surviving networks and plasticity", "Réseaux restants et plasticité"),
    ],
  ].map(([name, level, word, color, explanation], i) => ({
    id: "r" + i,
    name,
    level,
    word,
    color,
    explanation,
  }));
  const help = t(
    "图示沿用示例中的定性分档，仅用于排版演示。格数不表示实测比例或临床评分。",
    "Illustrative categories only. These marks are not percentages or clinical scores.",
    "Catégories illustratives uniquement, sans mesure ni notation clinique.",
  );
  return example(
    "ratings",
    t("分段等级", "Ordinal ratings", "Échelles qualitatives"),
    help,
    { rows },
    {
      root: stack(["title", "intro", "scores"], 13),
      title: title(
        t("人脑的容错能力分布", "Brain resilience · illustration", "Résilience cérébrale · exemple"),
      ),
      intro: note(help),
      scores: part("Stack", { gap: 14 }, ["entry"], { repeat: repeat("rows") }),
      entry: stack(["head", "rating", "why"], 5),
      head: row(["name", "grade"]),
      name: part("Label", { text: item("name") }),
      grade: part("Text", { text: item("word"), color: item("color") }),
      rating: part("Rating", { label: item("name"), value: item("level"), color: item("color"), count: 5 }),
      why: part("Note", { text: item("explanation") }),
    },
  );
}
function chain(t: Translation) {
  const steps = [
    [
      t("局部血管堵塞", "A vessel is blocked", "Obstruction locale"),
      t("氧气和葡萄糖供应骤减", "Less oxygen and glucose", "Apport réduit en oxygène et glucose"),
    ],
    [
      t("线粒体产生 ATP 的能力下降", "ATP production falls", "La production d’ATP baisse"),
      t("细胞能量供应不足", "Energy becomes scarce", "Déficit énergétique"),
    ],
    [
      t("离子泵失效", "Ion pumps fail", "Défaillance des pompes ioniques"),
      t("离子浓度差难以维持", "Ion gradients weaken", "Perte des gradients ioniques"),
    ],
    [
      t("细胞膜去极化", "Membrane depolarization", "Dépolarisation"),
      t("离子和水的分布变化", "Ions and water redistribute", "Redistribution des ions et de l’eau"),
    ],
    [
      t("细胞外谷氨酸积累", "Glutamate accumulates", "Accumulation de glutamate"),
      t("释放和回收失衡", "Release and uptake diverge", "Déséquilibre entre libération et recapture"),
    ],
    [
      t("钙离子大量进入神经元", "Calcium enters the neuron", "Entrée de calcium"),
      t("线粒体进一步受损", "Further mitochondrial injury", "Atteinte mitochondriale"),
    ],
    [
      t("细胞结构受损", "Cell structures are damaged", "Lésions cellulaires"),
      t("能量供应进一步下降", "Energy supply falls further", "La production d’énergie diminue encore"),
    ],
  ].map(([name, detail], i) => ({
    id: "s" + i,
    name,
    detail,
    color: i === 1 || i === 2 ? "amber" : i === 6 ? "violet" : "red",
    more: i < 6,
  }));
  const intro = t(
    "按顺序观察各个环节。图示仅保留一条简化路径。",
    "Follow one simplified chain of events.",
    "Suivre une chaîne simplifiée.",
  );
  return example(
    "chain",
    t("因果链", "Causal chain", "Chaîne causale"),
    intro,
    { steps },
    {
      root: stack(["title", "steps", "why"]),
      title: title(
        t("断供后的连锁变化", "After supply is interrupted", "Après une interruption de l’apport"),
      ),
      steps: part("Stack", { gap: 4 }, ["entry", "down"], { repeat: repeat("steps") }),
      entry: part("Box", { color: item("color"), pad: 10 }, ["text"]),
      text: part("Stack", { align: "center", gap: 2 }, ["name", "comment"]),
      name: part("Text", { text: item("name"), color: item("color") }),
      comment: part("Note", { text: item("detail") }),
      down: part("Stack", { align: "center" }, ["arrow"], { visible: { $item: "more" } }),
      arrow: part("Text", { text: "↓", color: "muted" }),
      why: note(intro),
    },
  );
}
function bars(t: Translation) {
  const caption = t(
    "两行共用 0–32 的刻度。上方用斜线标出 30 到 32 的区间。",
    "Both rows share the scale 0–32. Hatching shows the range.",
    "Échelle commune de 0 à 32. Les hachures indiquent l’intervalle.",
  );
  return example(
    "amount",
    t("数量与区间", "Amounts and ranges", "Quantités et intervalles"),
    caption,
    { low: 30, high: 32, small: 2, max: 32 },
    {
      root: stack(["title", "first", "top", "second", "bottom", "caption"], 13),
      title: title(
        t(
          "一分子葡萄糖能产生多少 ATP？",
          "ATP yield per glucose molecule",
          "Rendement en ATP par molécule de glucose",
        ),
      ),
      first: row(["a", "range"]),
      a: part("Label", { text: t("有氧代谢", "Aerobic metabolism", "Métabolisme aérobie") }),
      range: part("Interval", { low: read("low"), high: read("high"), approx: true }),
      top: part("Track", { height: 22 }, ["lower", "upper"]),
      lower: part("Fill", { to: ratio("low") }),
      upper: part("Fill", { from: ratio("low"), to: ratio("high"), hatched: true }),
      second: row(["b", "number"]),
      b: part("Label", { text: t("无氧糖酵解", "Anaerobic glycolysis", "Glycolyse anaérobie") }),
      number: part("Value", { value: read("small") }),
      bottom: part("Track", { height: 22 }, ["portion"]),
      portion: part("Fill", { to: ratio("small"), color: "amber" }),
      caption: note(caption),
    },
  );
}
function ratio(key: string) {
  return { $computed: "calculate", args: { formula: "a/b", a: read(key), b: read("max") } };
}

export function examples(language: Language = "zh") {
  const t = translateFor(language);
  return [objectives, ratings, chain, bars, routes, curve, lab, network, wave].map((fn) => fn(t));
}
