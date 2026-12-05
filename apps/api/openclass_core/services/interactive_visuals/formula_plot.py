"""Data passed to JSXGraph's function graphs and points in the portable board frame."""
from __future__ import annotations

import re
from typing import Annotated

from pydantic import Field, FiniteFloat, model_validator

from .content_model import ContentSchema, Identifier

Expression = Annotated[str, Field(min_length=1, max_length=512)]
Bounds = tuple[FiniteFloat, FiniteFloat]
# JessieCode parses and evaluates the arithmetic. Only numerical names and operators
# are accepted here, before a definition is passed to its interpreted function API.
_TOKEN = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|[A-Za-z][A-Za-z0-9_]*|[+*/^(),%-]|\s+")
_FUNCTIONS = frozenset("abs acos asin atan atan2 ceil cos cosh exp floor log ln max min pow round sin sinh sqrt tan tanh".split())
_CONSTANTS = {"PI", "EULER"}


class PlotFunction(ContentSchema):
    id: Identifier
    expression: Expression = Field(description="Right-hand side in JessieCode arithmetic, with explicit multiplication.")
    sample_at: list[FiniteFloat] = Field(min_length=1, max_length=2,
        description="An interior coordinate where the plotted function is defined and can be independently checked.")


class PlotPoint(ContentSchema):
    id: Identifier
    coordinates: list[Expression] = Field(min_length=2, max_length=3,
        description="Coordinates as arithmetic expressions of slider IDs or constants.")


class FormulaPlot(ContentSchema):
    x_range: Bounds
    y_range: Bounds
    z_range: Bounds | None = None
    functions: list[PlotFunction] = Field(default_factory=list, max_length=12)
    points: list[PlotPoint] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def validate_ranges(self):
        for bounds in (self.x_range, self.y_range, self.z_range):
            if bounds is not None and bounds[0] >= bounds[1]:
                raise ValueError("Plot axes need increasing finite bounds")
        return self

    def check_spec(self, spec):
        dimensions = 3 if spec.dimension == "3d" else 2
        if spec.kind != "state" or (self.z_range is not None) != (dimensions == 3):
            raise ValueError("The function plot needs axis ranges matching its dimension")
        objects = [item.id for item in (*self.functions, *self.points)]
        if not objects or len(objects) != len(set(objects)):
            raise ValueError("Each plotted object needs a unique ID")
        if spec.content_model is None or spec.content_model.content_ids != set(objects):
            raise ValueError("Use the same IDs for the mathematical objects and their content elements")
        params = {c.id for c in spec.controls}
        reserved = _CONSTANTS | _FUNCTIONS | {"constructor", "prototype", "this", "function", "return", "arguments"}
        if any(c.kind != "range" for c in spec.controls) or params.intersection(set(objects) | reserved):
            raise ValueError("Use distinct numerical slider and object names")
        keys = params.union(objects)
        required = {e.key for probe in spec.content_model.probes for e in probe.expectations}
        if not required <= keys or any(c.observable not in keys for c in spec.controls):
            raise ValueError("Use a plotted object or slider ID as the observation key")
        for function in self.functions:
            if len(function.sample_at) != dimensions - 1 or any(
                not low <= value <= high for value, (low, high) in zip(function.sample_at, (self.x_range, self.y_range))
            ):
                raise ValueError("A function sample must lie inside its plotted domain")
            _check_expression(function.expression, params | ({"x", "y"} if dimensions == 3 else {"x"}))
        for point in self.points:
            if len(point.coordinates) != dimensions:
                raise ValueError("Point coordinates must match the plot dimension")
            for coordinate in point.coordinates:
                _check_expression(coordinate, params)


def _check_expression(expression, variables):
    tokens = _TOKEN.findall(expression)
    if len(tokens) > 180 or "".join(tokens) != expression:
        raise ValueError("Use numeric expressions, explicit multiplication and parentheses")
    for token in tokens:
        if token[0].isalpha() and token not in variables | _FUNCTIONS | _CONSTANTS:
            raise ValueError("Unknown name in a plot expression: " + token)
