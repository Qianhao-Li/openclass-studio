type Fields = Record<string, unknown>;
function records(value: unknown): Fields[] {
  return (Array.isArray(value) ? value : [value]).filter(
    (v): v is Fields => !!v && typeof v === "object",
  );
}
function values(value: unknown): string {
  if (Array.isArray(value)) return value.map(values).join(", ");
  return typeof value === "string" || typeof value === "number" ? String(value) : "";
}

/** Describe displayed series and the selected part of a category axis using the public chart options. */
export function chartReading(option: Fields): string {
  const hidden = new Set(
    records(option.legend).flatMap((legend) =>
      Object.entries((legend.selected as Fields) || {})
        .filter(([, on]) => on === false)
        .map(([key]) => key),
    ),
  );
  const axes = records(option.xAxis),
    zooms = records(option.dataZoom);
  const lines: string[] = [];
  let length = 0;
  for (const series of records(option.series)) {
    const title = values(series.name);
    if (hidden.has(title)) continue;
    const axisIndex = Number(series.xAxisIndex || 0),
      axis = axes[axisIndex] || {};
    const labels = Array.isArray(axis.data) ? axis.data.map((v) => values(v?.value ?? v)) : [];
    const zoom = zooms.find((z) => [z.xAxisIndex ?? 0].flat().includes(axisIndex));
    if (title) lines.push(title);
    const axisNames = [
      values(axis.name),
      values(records(option.yAxis)[Number(series.yAxisIndex || 0)]?.name),
    ].filter(Boolean);
    if (axisNames.length) lines.push(axisNames.join(" / "));
    if (!Array.isArray(series.data)) continue;
    for (const [index, item] of series.data.entries()) {
      const data = item && typeof item === "object" && !Array.isArray(item) ? item : {};
      const name = values(data.name) || labels[index] || "";
      if (hidden.has(name)) continue;
      const value = data.value ?? item;
      if (zoom && labels.length) {
        const edge = (v: unknown, f: number) =>
          typeof v === "number"
            ? v
            : typeof v === "string"
              ? labels.indexOf(v)
              : Math.round(((labels.length - 1) * f) / 100);
        if (
          index < edge(zoom.startValue, Number(zoom.start ?? 0)) ||
          index > edge(zoom.endValue, Number(zoom.end ?? 100))
        )
          continue;
      }
      const row = [name, values(value)].filter(Boolean).join("\t");
      length += row.length + 1;
      if (length > 62000) {
        lines.push("…");
        return lines.join("\n");
      }
      if (row) lines.push(row);
    }
  }
  for (const z of zooms)
    lines.push(
      [
        values(z.startValue) || values(z.start) + "%",
        values(z.endValue) || values(z.end) + "%",
      ].join(" … "),
    );
  return lines.join("\n");
}
