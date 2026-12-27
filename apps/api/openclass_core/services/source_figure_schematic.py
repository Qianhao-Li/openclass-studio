"""Compile a labelled two-dimensional source diagram using fixed, non-executable primitives."""

from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict, Field

from .interactive_visuals.diagram_input import Link


class Point(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    id: str = Field(min_length=1, max_length=80)
    x: float
    y: float
    label: str = Field(default="", max_length=300)


class Schematic(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    width: float = Field(gt=0, le=10000)
    height: float = Field(gt=0, le=10000)
    points: list[Point] = Field(min_length=2, max_length=120)
    segments: list[Link] = Field(min_length=1, max_length=240)

    def option(self):
        scale = min(680 / self.width, 320 / self.height)
        positions = {p.id: (p.x * scale, p.y * scale) for p in self.points}
        if len(positions) != len(self.points) or any(
            not (0 <= p.x <= self.width and 0 <= p.y <= self.height) for p in self.points
        ):
            raise ValueError("Schematic points must have unique IDs and lie inside their frame")
        shapes = []

        def label(x, y, text):
            if text:
                shapes.append({"type": "text", "x": x, "y": y, "style": {
                    "text": text, "fill": "#182e46", "fontSize": 14,
                    "backgroundColor": "#fff", "padding": [1, 2]}})

        for edge in self.segments:
            if edge.source not in positions or edge.to not in positions:
                raise ValueError("Schematic segment refers to an unknown point")
            x1, y1 = positions[edge.source]
            x2, y2 = positions[edge.to]
            length = math.hypot(x2 - x1, y2 - y1)
            if not length:
                raise ValueError("Schematic segment has no direction or length")
            shapes.append({"type": "line", "shape": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
                           "style": {"stroke": "#304f72", "lineWidth": 2}})
            if edge.directed:
                dx, dy = (x2 - x1) / length, (y2 - y1) / length
                size = min(10, length / 3)
                back_x, back_y = x2 - size * dx, y2 - size * dy
                shapes.append({"type": "polygon", "style": {"fill": "#304f72"}, "shape": {"points": [
                    [x2, y2], [back_x - dy * size / 2, back_y + dx * size / 2],
                    [back_x + dy * size / 2, back_y - dx * size / 2]]}})
            label((x1 + x2) / 2 + 3, (y1 + y2) / 2 - 16, edge.label)
        for point in self.points:
            label(*positions[point.id], point.label)
        return {"graphic": shapes}
