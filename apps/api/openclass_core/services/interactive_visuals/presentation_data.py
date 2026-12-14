"""Resolve a quantitative view from the same labelled cells used by the document."""

from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
from typing import Literal
import unicodedata

from pydantic import BaseModel, ConfigDict, Field

from .table_cells import _VALUE, split_label
from .chart_semantics import check_whole, line_geometry, authored_option


class ChartFromTable(BaseModel):
    model_config = ConfigDict(extra="forbid")
    table_anchor: int = Field(ge=1)
    kind: Literal["bar", "line", "pie"]
    axis: Literal["auto", "value", "time", "category"] = "auto"
    label_column: str = Field(min_length=1)
    value_column: str = Field(min_length=1)
    labels: list[str] = Field(min_length=2)
    unit: str = Field(default="", max_length=80)


def resolve_table_chart(payload, evidence):
    if not isinstance(payload, dict) or "table_anchor" not in payload:
        return authored_option(payload)
    source = ChartFromTable.model_validate(payload)
    table = next((row.get("rows") for row in evidence if row["anchor"] == source.table_anchor), None)
    if not table or not table[0] or len(set(source.labels)) != len(source.labels):
        raise ValueError("Select unique category labels from one supplied table")
    headers = table[0]
    if any(headers.count(column) != 1 for column in (source.label_column, source.value_column)):
        raise ValueError("Use the exact header text for both selected columns")
    label_col, value_col = headers.index(source.label_column), headers.index(source.value_column)
    if label_col == value_col:
        raise ValueError("Select separate label and quantity columns")
    by_label = {}
    for row in table[1:]:
        if len(row) != len(headers):
            raise ValueError("A referenced table must be rectangular")
        label = row[label_col]
        by_label[label] = row[value_col] if label not in by_label else None
    name, unit = split_label(headers[value_col])
    unit = unicodedata.normalize("NFKC", unit or source.unit)
    if source.unit and unit != unicodedata.normalize("NFKC", source.unit):
        raise ValueError("The chart unit differs from the table header")
    numbers = []
    suffixes = set()
    for label in source.labels:
        match = _VALUE.fullmatch(unicodedata.normalize("NFKC", by_label.get(label) or "").strip())
        if not match:
            raise ValueError("Each selected label must identify one numeric table cell")
        value = Decimal(match[1].replace(",", "").replace("−", "-"))
        if not value.is_finite() or abs(value) > 2**53 - 1 or Decimal(str(float(value))) != value:
            raise ValueError("The chart cannot accurately encode this table value")
        suffix = match[2]
        suffixes.add(suffix)
        if len(suffixes) > 1 or (suffix and unit and suffix != unit):
            raise ValueError("The selected measures use different units")
        unit = unit or suffix
        numbers.append(int(value) if value == value.to_integral_value() else float(value))
    if source.kind == "pie":
        if len(source.labels) != len(table) - 1:
            raise ValueError("A pie must cover the full table. Use bars to compare selected rows.")
        check_whole(numbers, unit)
        data = [{"name": label, "value": n} for label, n in zip(source.labels, numbers, strict=True)]
        return {
            "tooltip": {"trigger": "item"},
            "legend": {"type": "scroll", "bottom": 0},
            "series": [
                {
                    "type": "pie",
                    "name": source.value_column,
                    "radius": ["34%", "61%"],
                    "data": data,
                    "label": {"formatter": "{b} {c}%" if unit == "%" else "{b} {d}%"},
                }
            ],
        }
    horizontal = {"type": "category", "data": source.labels}
    if source.kind == "line":
        horizontal, numbers = line_geometry(source.labels, numbers, source.label_column, source.axis)
    return {
        "tooltip": {"trigger": "axis"},
        "grid": {"containLabel": True},
        "xAxis": horizontal,
        "yAxis": {"type": "value", "name": unit},
        "series": [{"type": source.kind, "name": name, "data": numbers}],
    }


def chart_binding(table, selection, seed):
    """Reuse the portable table link where its ordering and units exactly match."""
    from .table_binding import BoundPoint, TableSeries, _read
    from .table_cells import _cell

    source = ChartFromTable.model_validate(selection)
    if len(source.labels) > 100:
        return None
    copied = deepcopy(table)
    cells = [r.get("content", []) for r in copied.get("content", [])]
    if not cells or any(len(row) != len(cells[0]) for row in cells):
        return None
    headers = [_cell(c) for c in cells[0]]
    if any(headers.count(k) != 1 for k in (source.label_column, source.value_column)):
        return None
    label_column, value_column = headers.index(source.label_column), headers.index(source.value_column)

    def identify(node, position):
        attrs = node.setdefault("attrs", {})
        if not attrs.get("blockId"):
            attrs["blockId"] = "bcell_" + sha256((seed + "/" + position).encode()).hexdigest()[:24]
        return attrs["blockId"]

    points = []
    labels = set(source.labels)
    for i, row in enumerate(cells[1:], 1):
        if _cell(row[label_column]) in labels:
            points.append(
                BoundPoint(
                    label=identify(row[label_column], f"{i}/{label_column}"),
                    value=identify(row[value_column], f"{i}/{value_column}"),
                )
            )
    if len(points) != len(source.labels):
        return None
    if source.kind == "pie" and len(points) != len(cells)-1:
        return None
    field = identify(cells[0][value_column], f"0/{value_column}")
    _, header_unit = split_label(source.value_column)
    binding = TableSeries(
        table=identify(copied, "table"), field=field, orientation="rows", points=points, unit=source.unit or header_unit
    )
    reading = _read(copied, binding)
    if reading is None or reading[1] != source.labels:
        return None
    return copied, binding.model_dump()
