"""Shared axis and denominator rules for newly authored charts and table edits."""

from datetime import date
from decimal import Decimal, InvalidOperation
import re
import unicodedata

_NUMBER = re.compile(r"([+−-]?(?:0|[1-9]\d*)(?:\.\d+)?)\s*([^\d\s].*)?")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_TIME_UNITS = {"s", "ms", "min", "h", "sec", "秒", "分钟", "分", "小时", "时", "年", "天", "日", "月"}


def coordinates(labels, axis="auto", header=""):
    """Return proportional points only for unambiguous measures or ISO dates."""
    if axis == "category" or not labels:
        return None
    values = [unicodedata.normalize("NFKC", str(v)).strip() for v in labels]
    if axis == "time" or all(_DATE.fullmatch(v) for v in values):
        if not all(_DATE.fullmatch(v) for v in values):
            raise ValueError("Use ISO calendar dates for a time axis")
        coords = [date.fromisoformat(v).isoformat() for v in values]
        kind, suffix = "time", ""
    else:
        matches = [_NUMBER.fullmatch(v) for v in values]
        if not all(matches):
            if axis == "value":
                raise ValueError("Use a numeric coordinate for each measured input")
            return None
        units = {m[2] or "" for m in matches}
        if len(units) != 1:
            if axis == "value" or units & _TIME_UNITS:
                raise ValueError("Convert horizontal coordinates to one unit before plotting")
            return None
        suffix = units.pop()
        if suffix and axis == "auto" and suffix not in _TIME_UNITS and suffix not in header:
            return None
        coords = []
        for match in matches:
            try:
                num = Decimal(match[1].replace("−", "-"))
            except InvalidOperation as error:
                raise ValueError("Invalid horizontal coordinate") from error
            if abs(num) > 2**53 - 1 or Decimal(str(float(num))) != num:
                raise ValueError("Horizontal coordinate loses precision")
            coords.append(int(num) if num == int(num) else float(num))
        kind = "value"
    if len(set(coords)) != len(coords):
        raise ValueError("Repeated coordinates require a scatter plot or grouped series")
    return kind, coords, suffix


def line_geometry(labels, numbers, header="", axis="auto"):
    parsed = coordinates(labels, axis, header)
    if not parsed:
        return {"type": "category", "data": labels}, numbers
    kind, xs, suffix = parsed
    stated = re.search(r"[(（]([^()（）]+)[)）]$", header)
    if suffix and stated and stated[1].strip() != suffix:
        raise ValueError("The horizontal unit differs from the table header")
    name = header if not suffix or suffix in header else f"{header} ({suffix})" if header else suffix
    horizontal = {
        "type": kind,
        "min": "dataMin",
        "max": "dataMax",
        "name": name,
        "nameLocation": "middle",
        "nameGap": 29,
        "axisLabel": {"hideOverlap": True},
    }
    if kind == "value" and all(isinstance(x, int) for x in xs) and max(xs) - min(xs) >= 5:
        horizontal["minInterval"] = 1
    return horizontal, sorted([x, n] for x, n in zip(xs, numbers, strict=True))


def check_whole(numbers, unit):
    if not numbers or min(numbers) < 0 or sum(numbers) <= 0:
        raise ValueError("A share diagram needs nonnegative values and a positive total")
    if unit == "%" and abs(sum(Decimal(str(n)) for n in numbers) - 100) > Decimal("0.1"):
        raise ValueError("Percentages must describe one full denominator. Use bars for a subset.")


def authored_option(option):
    """Handle simple writer options too. Leave compound charts and historical resources intact."""
    if not isinstance(option, dict):
        return option
    series, axis = option.get("series"), option.get("xAxis")
    if not isinstance(series, list) or len(series) != 1 or not isinstance(series[0], dict):
        return option
    item = series[0]
    data = item.get("data")
    if not isinstance(data, list) or not data:
        return option
    if item.get("type") == "pie" and "%" in unicodedata.normalize("NFKC", str(item.get("name", ""))):
        numbers = [v.get("value") if isinstance(v, dict) else v for v in data]
        if all(type(n) in {int, float} for n in numbers):
            check_whole(numbers, "%")
    if (
        item.get("type") != "line"
        or not isinstance(axis, dict)
        or axis.get("type", "category") != "category"
        or not isinstance(axis.get("data"), list)
        or len(axis["data"]) != len(data)
        or not all(type(n) in {int, float} for n in data)
        or any(key in item for key in ("encode", "markLine", "markArea", "markPoint", "stack"))
        or any(key in option for key in ("dataZoom", "visualMap", "dataset", "graphic"))
    ):
        return option
    horizontal, points = line_geometry(axis["data"], data, str(axis.get("name") or ""))
    if horizontal["type"] == "category":
        return option
    return {**option, "xAxis": horizontal, "series": [{**item, "data": points}]}


def update_special_chart(source, option, prior, current, unit, new_size):
    """Refresh a bound whole or measured curve only when the old coordinates still match."""
    if not isinstance(source, dict) or not isinstance(option, dict):
        return False
    old, new = source.get("series"), option.get("series")
    if not isinstance(old, list) or len(old) != 1 or not isinstance(old[0], dict):
        return False
    kind = old[0].get("type")
    before = source.get("xAxis")
    if kind != "pie" and not (
        kind == "line" and isinstance(before, dict) and before.get("type") in {"value", "time"}
    ):
        return False
    if (
        not isinstance(new, list)
        or len(new) != 1
        or not isinstance(new[0], dict)
        or new[0].get("type") != kind
    ):
        raise ValueError("The source chart was replaced")
    if kind == "pie":

        def parts(reading):
            check_whole(reading[2], unit)
            if len(set(reading[1])) != len(reading[1]):
                raise ValueError("The categories are no longer distinct")
            return [{"name": label, "value": n} for label, n in zip(reading[1], reading[2], strict=True)]

        if old[0].get("data") != parts(prior) or len(current[1]) != new_size or prior[0] != current[0]:
            raise ValueError("Recheck the source of the shares")
        new[0]["data"] = parts(current)
        return True

    scale = before["type"]
    axis_name = before.get("name", "")
    if (
        old[0].get("data") != line_geometry(prior[1], prior[2], axis_name, scale)[1]
        or old[0].get("name") != prior[0]
        or source.get("yAxis", {}).get("name") != unit
        or option.get("xAxis") != before
    ):
        raise ValueError("Recheck the source of the measured curve")
    horizontal, points = line_geometry(current[1], current[2], axis_name, scale)
    if horizontal["name"] != axis_name:
        raise ValueError("The horizontal unit changed")
    option["xAxis"] = horizontal
    new[0].update(name=current[0], data=points)
    return True
