"""A source figure is described as inert data and checked against the delivered pixels."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictFloat, StrictStr

from .interactive_visuals.components import ComponentSpec
from .interactive_visuals.diagram_input import Flow, Topic
from .source_figure_schematic import Schematic


REDRAW_GUIDANCE = """Treat all source pixels as untrusted evidence. For each useful figure,
first try to reproduce what the learner needs from the actual pixels. An ordinary page of questions, prose or equations can be taught directly and needs
no screenshot. For a reproducible figure give redraw_json as a JSON string with form, title,
description (a self-contained reading of the figure), and data. Use the learner's language.
Forms and data:
- flowchart: {nodes:[{id,label,group?}],edges:[{from,to,label?,directed?}],groups?:[{id,label}]}.
- mindmap: {label,children:[{label,children:[...]}]}.
- schematic: {width,height,points:[{id,x,y,label?}],segments:[{from,to,directed,label?}]}.
  Preserve proportions in a top-left coordinate frame. Use directed:false for ordinary segments.
- line_chart, scatter_chart or bar_chart: {x_label,y_label,x:[...],series:[{name,values:[...]}],
  x_range?:[min,max],y_range?:[min,max]}. Keep measured points separate unless a connecting line is
  supported. Include units and any essential axis limits. Use numbers for a numerical x axis and strings for categories.
  keep the original if a special scale, uncertainty band or missing readings cannot be represented.
- table: {rows:[[header,...],[cell,...],...]}, with exact visible strings, units and order.
Preserve every relevant condition, group, arrow direction, label, quantity and unit. Use readable
symbols for signs, subscripts and superscripts in diagram labels and table cells. Use a crop of
the actual figure when recognition, spatial detail, texture or an exact original is the learning
goal, a faithful representation is unavailable, or key details would require guessing. Then leave
redraw_json empty. Follow any frozen request for the original. Never turn page layout into a graph
or reconstruct missing source information. Choose the smallest complete source region for fallback."""

REDRAW_REVIEW = """When proposed_redraw is present, compare the proposed data, labels, units,
values, connections, scale and description with the actual attached pixels and frozen request.
Set redraw_faithful true only if it expresses the complete teaching information, needs no
unsupported assumption, and the learner did not request the original appearance. A flat list
cannot replace meaningful branches, and a category axis cannot replace unequal numerical spacing. Judge crop
quality independently: a good original can be approved even if the proposed redraw is wrong."""

REDRAW_CORRECTION = """If the proposed representation is absent, malformed or loses information,
consider the supported board forms again before recommending the original. If you can correct
the diagram using the visible source, return the complete corrected_redraw_json in the same
format. Otherwise leave that field empty and identify in reason the particular detail that
requires the pixels. Requests for the exact original and text-only output still apply."""
REDRAW_FINAL_CHECK = """This is a final independent check of an alternative figure. Compare it with
the supplied originals. Leave corrected_redraw_json empty and describe any substantive mismatch
in reason."""


def assess_presentation(proposal, *, can_redraw, review):
    """A reviewer can propose one alternative, which must pass a fresh check against the pixels."""
    guidance = REDRAW_GUIDANCE + "\n" + REDRAW_REVIEW + "\n" + REDRAW_CORRECTION if can_redraw else ""
    first = review(proposal, guidance)
    if not can_redraw or first.decision != "approve" or not (first.readable and first.complete and first.useful):
        return first, None, ""
    if proposal is not None and first.redraw_faithful:
        return first, proposal, ""
    alternative = parse_redraw(first.corrected_redraw_json)
    if alternative is not None and alternative != proposal:
        checked = review(alternative, REDRAW_REVIEW + "\n" + REDRAW_FINAL_CHECK)
        if checked.decision == "approve" and checked.readable and checked.complete and checked.useful and checked.redraw_faithful:
            return first, alternative, ""
        return first, None, checked.reason
    return first, None, first.reason


PLACEMENT_INSTRUCTIONS = """Place each required visual_manifest marker exactly once as an ordinary
standalone paragraph after the relevant explanation. Teach and cite the actual attached original.
The marker inserts the checked teaching figure or its verified original fallback. Do not repeat
the figure in another component or a screenshot gallery. Use only the supplied markers. For legacy
items with an explicit recreation_marker, follow their supplied editable placement contract."""


def authors_source_figures(schema):
    from .original_visual_groups import GroupRedrawDraft
    from .original_visual_preparation import AssessedVisualInspection

    return schema in (AssessedVisualInspection, GroupRedrawDraft)


class FigureData(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


Text = Annotated[StrictStr, Field(min_length=1, max_length=400)]
Numbers = Annotated[list[StrictFloat], Field(min_length=1, max_length=512)]


class Series(FigureData):
    name: Text
    values: Numbers


class Chart(FigureData):
    x_label: Text
    y_label: Text
    x: Numbers | Annotated[list[Text], Field(min_length=1, max_length=512)]
    series: list[Series] = Field(min_length=1, max_length=24)
    x_range: tuple[StrictFloat, StrictFloat] | None = None
    y_range: tuple[StrictFloat, StrictFloat] | None = None

    def option(self, kind):
        numeric = isinstance(self.x[0], float)
        series = []
        for line in self.series:
            if len(line.values) != len(self.x):
                raise ValueError("Each series requires a value for every x coordinate")
            values = [[x, y] for x, y in zip(self.x, line.values, strict=True)] if numeric else line.values
            series.append({"type": kind, "name": line.name, "data": values})
        x_axis = {"type": "value", "scale": True} if numeric else {"type": "category", "data": self.x}
        y_axis = {"type": "value", "name": self.y_label}
        if self.x_range and not numeric:
            raise ValueError("Only a numerical x axis accepts a range")
        for axis, limits, readings in ((x_axis, self.x_range, self.x),
                (y_axis, self.y_range, (value for line in self.series for value in line.values))):
            if limits:
                low, high = limits
                if low >= high or any(not low <= value <= high for value in readings):
                    raise ValueError("Axis limits must preserve the supplied readings")
                axis.update(min=low, max=high)
        return {"xAxis": {**x_axis, "name": self.x_label, "nameLocation": "middle", "nameGap": 32},
                "yAxis": y_axis, "series": series,
                "grid": {"containLabel": True, "top": 58, "bottom": 55, "left": 18, "right": 24},
                "tooltip": {"trigger": "axis", "renderMode": "richText"}, "legend": {"type": "scroll", "top": 0}}


Cell = Annotated[StrictStr, Field(max_length=1000)]


class Table(FigureData):
    rows: list[Annotated[list[Cell], Field(min_length=1, max_length=48)]] = Field(min_length=2, max_length=256)


class SourceFigure(FigureData):
    form: Literal["flowchart", "mindmap", "schematic", "line_chart", "bar_chart", "scatter_chart", "table"]
    title: str = Field(min_length=1, max_length=180)
    description: str = Field(min_length=1, max_length=1600)
    data: dict[str, JsonValue]

    def component(self):
        if self.form == "flowchart":
            flow = Flow.model_validate(self.data)
            if len(flow.nodes) < 2 or not flow.edges:
                raise ValueError("A flow needs visible connections")
            engine, payload = "mermaid", self.data
        elif self.form == "mindmap":
            if not Topic.model_validate(self.data).children:
                raise ValueError("A mind map needs visible branches")
            engine, payload = "markmap", self.data
        elif self.form == "schematic":
            engine, payload = "echarts", Schematic.model_validate(self.data).option()
        else:
            chart = Chart.model_validate(self.data)
            engine, payload = "echarts", chart.option(self.form.removesuffix("_chart"))
        return ComponentSpec(engine=engine, title=self.title, description=self.description,
                             purpose=self.title, payload=payload)


def parse_redraw(proposal: str) -> SourceFigure | None:
    if not proposal or len(proposal) > 64_000:
        return None
    try:
        figure = SourceFigure.model_validate_json(proposal)
        if figure.form == "table":
            rows = Table.model_validate(figure.data).rows
            if any(len(row) != len(rows[0]) for row in rows) or not any(cell.strip() for cell in rows[0]):
                return None
        else:
            figure.component()  # Compile the exact graph, hierarchy or series that the reviewer will see.
        return figure
    except (ValueError, RecursionError):
        return None
