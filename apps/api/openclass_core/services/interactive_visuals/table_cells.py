"""Numeric cell and axis helpers for portable single-series bindings."""

import re
import math

_UNIT = re.compile(r"(.*?)\s*[(（]([^()（）]{1,24})[)）]\s*$")
_VALUE = re.compile(
    r"([+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+\-]?\d+)?)\s*([%％°℃℉€£¥$A-Za-z\u3400-\u9fff][\w/·²³°%-]{0,19}|)"
)


def _cell(cell):
    if cell.get("type") not in {"tableHeader", "tableCell"}:
        return None
    attrs = cell.get("attrs", {})
    paragraphs = cell.get("content", [])
    if (
        attrs.get("rowspan", 1) != 1
        or attrs.get("colspan", 1) != 1
        or len(paragraphs) != 1
        or paragraphs[0].get("type") != "paragraph"
    ):
        return None
    parts = paragraphs[0].get("content", [])
    if any(p.get("type") != "text" for p in parts):
        return None
    return "".join(p["text"] for p in parts).strip()


def split_label(header):
    match = _UNIT.fullmatch(header)
    return (match[1].strip(), match[2].strip()) if match else (header, "")


def _axis(option, series, axis_key):
    axes = option.get(axis_key)
    axes = [axes] if isinstance(axes, dict) else axes
    from openclass_core.services.interactive_visuals.multi_series import axis_index
    try:
        index = axis_index(option, series, axis_key)
    except ValueError:
        return None
    if not isinstance(axes, list) or type(index) is not int or not 0 <= index < len(axes):
        return None
    axis = axes[index]
    if (
        not isinstance(axis, dict)
        or axis.get("type", "value") != "value"
        or "data" in axis
        or series.get(axis_key + "Id", axis.get("id")) != axis.get("id")
    ):
        return None
    return axis


def expand_corrected_axis(option, series, previous, data):
    """Keep a correction visible without changing independent axes or a pre-existing zoom window."""
    if option.get("dataZoom"):
        return
    for key in ("xAxis", "yAxis"):
        axis = _axis(option, series, key)
        if not axis:
            continue
        step = axis.get("interval")
        for name, extreme, sign in (("max", max, 1), ("min", min, -1)):
            bound = axis.get(name)
            if type(bound) not in (int, float) or not math.isfinite(bound):
                continue
            new = extreme(data)
            if sign * (extreme(previous) - bound) > 0 or sign * (new - bound) <= 0:
                continue
            other = [
                s.get("data", [])
                for s in option.get("series", [])
                if isinstance(s, dict) and s is not series and _axis(option, s, key) is axis
            ]
            if any(
                not values
                or not all(type(v) in (int, float) and math.isfinite(v) for v in values)
                or sign * (extreme(values) - bound) > 0
                for values in other
            ):
                continue
            if type(step) in (int, float) and math.isfinite(step) and step > 0:
                turns = sign * new / step
                if math.isfinite(turns) and abs(turns) < 2**51:
                    limit = sign * (math.ceil(turns) + 1) * step
                    if math.isfinite(limit):
                        axis[name] = limit
                        continue
            axis.pop(name, None)  # Use the chart's ordinary automatic bound for this axis only.
