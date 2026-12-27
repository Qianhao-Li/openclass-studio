"""Reconcile declared ECharts series against cells in one or more native tables."""

from copy import deepcopy

from .components import ComponentArtifact, ComponentSpec


def axis(option, name, index):
    value = option.get(name)
    if type(index) is not int or index < 0:
        raise ValueError("Invalid bound chart axis")
    if isinstance(value, list):
        value = value[index] if index < len(value) else None
    elif index:
        value = None
    if not isinstance(value, dict):
        raise ValueError("The bound chart axis is missing")
    return value


def axis_index(option, series, name):
    index = series.get(name + "Index", 0)
    requested = series.get(name + "Id")
    if requested is not None:
        axes = option.get(name)
        matches = [
            i
            for i, candidate in enumerate(axes if isinstance(axes, list) else [axes])
            if isinstance(candidate, dict) and candidate.get("id") == requested
        ]
        if len(matches) != 1 or name + "Index" in series and matches[0] != index:
            raise ValueError(
                "A series refers to an ambiguous or conflicting axis identity"
            )
        index = matches[0]
    axis(option, name, index)
    return index


def series_map(option):
    if not isinstance(option, dict) or not isinstance(option.get("series"), list):
        raise ValueError("The component has no typed measurement series")
    result = {}
    for series in option["series"]:
        if not isinstance(series, dict):
            raise ValueError("Invalid chart series")
        key = series.get("id")
        if key is not None:
            if not isinstance(key, str) or not key or key in result:
                raise ValueError("A chart series has an ambiguous identity")
            result[key] = series
    return result


def readings(option, rule, tables):
    from .table_binding import _read

    series = series_map(option)
    result, axes = {}, {}
    for edge in rule.series:
        source = edge.source
        target = series.get(edge.id)
        if not target or target.get("type") not in {"line", "bar", "scatter"}:
            raise ValueError("The bound series was removed or replaced")
        x = axis_index(option, target, "xAxis")
        y = axis_index(option, target, "yAxis")
        if (
            axis(option, "xAxis", x).get("type", "category") != "category"
            or axis(option, "yAxis", y).get("name", "") != source.unit
        ):
            raise ValueError("The chart axes no longer match the measured field")
        table = tables.get(source.table)
        value_ids = {point.value for point in source.points}
        if table and any(
            cell.get("attrs", {}).get("blockId") in value_ids
            and cell.get("attrs", {}).get("bindingStatus") == "snapshot"
            for row in table.get("content", [])
            for cell in row.get("content", [])
        ):
            raise ValueError("A source calculation is now a snapshot")
        row = _read(table, source)
        if row is None or len(set(row[1])) != len(row[1]):
            raise ValueError(
                "The source cells cannot establish unique categories and values"
            )
        # All series were linked in axis category order when authored, including across tables.
        # A sort in either native table cannot pair an amount with a different observation.
        index = {key: i for i, key in enumerate(row[3])}
        indices = [index[p.value] for p in source.points]
        labels = [row[1][i] for i in indices]
        if x in axes and axes[x] != labels:
            raise ValueError("Sources on the same category axis now disagree")
        axes[x] = labels
        result[edge.id] = (
            row[0],
            labels,
            [row[2][i] for i in indices],
            [p.value for p in source.points],
            x,
            y,
        )
    return result


def update_multi_view(
    attrs, rule, old_tables, tables, old_art, art, save, preserve_axis
):
    from .table_cells import expand_corrected_axis

    if not all(
        isinstance(a, ComponentArtifact) and a.spec.engine == "echarts"
        for a in (old_art, art)
    ):
        raise ValueError(
            "The bound component cannot display multiple measurement series"
        )
    before = old_art.spec.payload
    option = deepcopy(art.spec.payload)
    originals, current = series_map(before), series_map(option)
    prior = readings(before, rule, old_tables)
    fresh = readings(option, rule, tables)
    for key, (name, labels, values, _, x, y) in prior.items():
        next_name, next_labels, next_values, _, nx, ny = fresh[key]
        if (
            (nx, ny) != (x, y)
            or originals[key].get("name") != name
            or originals[key].get("data") != values
            or axis(before, "xAxis", x).get("data") != labels
        ):
            raise ValueError("The saved chart differs from its bound series")
        target = current[key]
        x_axis = axis(option, "xAxis", x)
        if (
            target.get("data") not in (values, next_values)
            or target.get("name") not in (name, next_name)
            or x_axis.get("data") not in (labels, next_labels)
        ):
            raise ValueError(
                "The proposed chart has an independent edit to a bound field"
            )
        if labels != next_labels and any(
            axis_index(option, s, "xAxis") == x and s.get("id") not in fresh
            for s in option["series"]
        ):
            raise ValueError(
                "Another series shares the changed axis without a declared source"
            )
        if values != next_values and not preserve_axis:
            expand_corrected_axis(option, target, values, next_values)
        target.update(name=next_name, data=next_values)
        x_axis["data"] = next_labels
    if option != art.spec.payload:
        spec = ComponentSpec.model_validate(
            {**art.spec.model_dump(), "payload": option}
        )
        attrs["artifactHash"] = save(
            art.model_copy(update={"spec": spec, "preview_png": ""})
        )


def surviving_series(rule, original, previous_tables, current_tables):
    """Freeze invalid series independently when their shared axis can still be preserved."""
    from .table_binding import MultiSeries

    if not isinstance(original, ComponentArtifact) or original.spec.engine != "echarts":
        return None
    option = original.spec.payload
    try:
        series = series_map(option)
    except ValueError:
        return None
    candidates = {}
    for edge in rule.series:
        single = rule.model_copy(update={"series": [edge]})
        try:
            old = readings(option, single, previous_tables)[edge.id]
            new = readings(option, single, current_tables)[edge.id]
            x = old[4]
            if (
                series[edge.id].get("name") == old[0]
                and series[edge.id].get("data") == old[2]
                and axis(option, "xAxis", x).get("data") == old[1]
            ):
                candidates[edge.id] = (edge, new[1], x)
        except (ValueError, KeyError, TypeError):
            continue
    keep = []
    for edge, labels, x in candidates.values():
        current_axis = axis(option, "xAxis", x).get("data")
        siblings = [s for s in option["series"] if axis_index(option, s, "xAxis") == x]
        if labels != current_axis and any(
            s.get("id") not in candidates or candidates[s["id"]][1] != labels
            for s in siblings
        ):
            continue
        keep.append(edge)
    if not keep:
        return None
    kept = {e.id for e in keep}
    frozen = [*rule.snapshots, *(e.id for e in rule.series if e.id not in kept)]
    return MultiSeries(series=keep, snapshots=frozen) if frozen else None
