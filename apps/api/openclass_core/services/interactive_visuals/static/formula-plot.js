// JSXGraph's native objects and interpreted JessieCode run entirely inside the course frame.
(() => {
  const spec = window.__OC_CONFIG.spec;
  const plot = spec.formula_plot;
  const spatial = spec.dimension === "3d";
  const mount = document.getElementById("oc-function-plot");
  const readouts = mount.nextElementSibling;
  const labels = new Map(spec.content_model.elements.map(item => [item.id, item.label]));
  const parameterNames = spec.controls.map(control => control.id);
  const colors = ["#245b8e", "#287563", "#8c4e82", "#ac693b"];
  const home = spatial ? [-6, 5.5, 6, -5.5] :
    [plot.x_range[0], plot.y_range[1], plot.x_range[1], plot.y_range[0]];
  JXG.Options.jc.compile = false;
  const board = JXG.JSXGraph.initBoard(mount.id, {
    renderer: "canvas", boundingbox: home, axis: !spatial, keepaspectratio: !spatial,
    showCopyright: false, showNavigation: false, showInfobox: false,
    resize: {enabled: false}, pan: {enabled: !spatial, needShift: false},
    zoom: {enabled: true, wheel: true, needShift: false},
  });
  const view = spatial ? board.create("view3d", [
    [-3.5, -3.5], [7, 7], [plot.x_range, plot.y_range, plot.z_range],
  ], {
    projection: "parallel", trackball: {enabled: true, button: 0, key: "none"},
    az: {slider: {visible: false}}, el: {slider: {visible: false}}, bank: {slider: {visible: false}},
  }) : null;
  const homeBounds = board.getBoundingBox();
  const homeAngles = view && {...view.angles};
  const objects = new Map();
  const rows = [];
  let parameters = Object.fromEntries(spec.controls.map(control => [control.id, control.default]));

  function formula(expression, axes) {
    const controls = parameterNames.filter(name => !axes.includes(name));
    const evaluate = board.jc.snippet(expression, true, [...axes, ...controls].join(","), false);
    return (...coordinates) => evaluate(...coordinates, ...controls.map(name => parameters[name]));
  }

  function addRow(id, name, value) {
    const term = document.createElement("dt"), output = document.createElement("dd");
    term.textContent = name;
    output.dataset.plotValue = id;
    readouts.append(term, output);
    rows.push({output, value});
  }

  board.suspendUpdate();
  for (const [i, item] of plot.functions.entries()) {
    const fn = formula(item.expression, spatial ? ["x", "y"] : ["x"]);
    const style = {strokeColor: colors[i % colors.length], strokeWidth: spatial ? 1 : 2, fixed: true};
    const graph = spatial ?
      view.create("functiongraph3d", [fn, plot.x_range, plot.y_range], {...style, stepsU: 18, stepsV: 18}) :
      board.create("curve", [x => x, fn, ...plot.x_range], style);
    objects.set(item.id, () => spatial ? graph.Z(...item.sample_at) : graph.Y(item.sample_at[0]));
    addRow(item.id, labels.get(item.id), () => (spatial ? "z = " : "y = ") + item.expression);
  }
  for (const item of plot.points) {
    const coordinates = item.coordinates.map(expression => formula(expression, []));
    const style = {name: labels.get(item.id), fixed: true, size: 4, strokeColor: "#832e21",
      fillColor: "#e86947", label: {display: "internal", parse: false}};
    const point = spatial ? view.create("point3d", [() => coordinates.map(fn => fn())], style) :
      board.create("point", coordinates, style);
    const value = () => spatial ? [point.X(), point.Y(), point.Z()] : [point.X(), point.Y()];
    objects.set(item.id, value);
    // Read precisely the coordinates of the object shown by JSXGraph.
    addRow(item.id, labels.get(item.id) + (spatial ? " (x, y, z)" : " (x, y)"),
      () => "(" + value().map(n => Number(n.toPrecision(8))).join(", ") + ")");
  }
  board.unsuspendUpdate();

  OpenClassVisual.register({
    render(ctx) {
      parameters = ctx.parameters;
      if (board.canvasWidth !== mount.clientWidth || board.canvasHeight !== mount.clientHeight) {
        board.resizeContainer(mount.clientWidth, mount.clientHeight, true);
      }
      board.update();
      for (const row of rows) row.output.textContent = row.value();
      return {...parameters, ...Object.fromEntries(Array.from(objects, ([id, read]) => [id, read()]))};
    },
    reset() {
      board.setBoundingBox(homeBounds, !spatial);
      if (view) {
        view.bank_slide.setValue(homeAngles.bank);
        view.setView(homeAngles.az, homeAngles.el);
      }
    },
    cameraPose(canvas) {
      if (!view || canvas !== board.renderer.canvasRoot) return null;
      const [left, top, right, bottom] = board.getBoundingBox();
      return {
        direction: view.matrix3DRot[3].slice(1), distance: view.getCameraDistance(), zoom: board.unitX,
        target: [(left + right) / 2, (top + bottom) / 2, 0], angles: {...view.angles},
      };
    },
  });
})();
