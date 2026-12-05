from __future__ import annotations

import math
import base64
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from .formula_plot import FormulaPlot
from .content_model import VisualContentModel, ContentBinding, validate_model_spec, validate_bindings


class VisualModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VisualControl(VisualModel):
    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,47}$")
    label: str = Field(min_length=1, max_length=160)
    kind: Literal["range", "select", "toggle"]
    default: float | str | bool
    minimum: float = 0
    maximum: float = 1
    step: float = 0.1
    options: list[str] = Field(default_factory=list, max_length=32)
    unit: str = ""
    observable: str = Field(min_length=1, max_length=80,
        description="Exact JSON property key returned by render(ctx). Use a short ASCII identifier, never descriptive prose.")

    @model_validator(mode="after")
    def validate_control(self):
        if self.kind == "range":
            if not all(math.isfinite(v) for v in (self.minimum, self.maximum, self.step)):
                raise ValueError("Control bounds must be finite")
            if self.maximum <= self.minimum or self.step <= 0:
                raise ValueError("Invalid control range")
            if isinstance(self.default, bool) or not isinstance(self.default, (int, float)) or not self.minimum <= self.default <= self.maximum:
                raise ValueError("Default is outside control bounds")
        elif self.kind == "select" and (len(set(self.options)) < 2 or self.default not in self.options):
            raise ValueError("Select controls require distinct choices and a valid default")
        elif self.kind == "toggle" and not isinstance(self.default, bool):
            raise ValueError("Toggle default must be boolean")
        return self


class VisualGoal(VisualModel):
    description: str = Field(min_length=1, max_length=400)
    control_ids: list[str] = Field(min_length=1, max_length=16)


class VisualTimeline(VisualModel):
    mode: Literal["time", "stage"]
    duration: float = Field(gt=0, le=1e9)
    unit: str = Field(min_length=1, max_length=24)
    stages: list[str] = Field(default_factory=list, max_length=32)


class InteractiveVisualSpec(VisualModel):
    title: str = Field(min_length=1, max_length=180)
    description: str = Field(min_length=1, max_length=1200)
    kind: Literal["state", "process"]
    dimension: Literal["2d", "3d"] = "2d"
    assumptions: list[str] = Field(default_factory=list, max_length=24)
    goals: list[VisualGoal] = Field(min_length=1, max_length=12)
    controls: list[VisualControl] = Field(max_length=16)
    timeline: VisualTimeline | None = None
    seed: int = Field(default=1, ge=0, le=2147483647)
    content_model: VisualContentModel | None = None

    formula_plot: FormulaPlot | None = Field(default=None, exclude_if=lambda value: value is None,
        description="Use JSXGraph for explicit functions and points. Null for a custom model or process.")

    @model_validator(mode="after")
    def validate_interactions(self):
        ids = {c.id for c in self.controls}
        available = ids | ({"timeline"} if self.kind == "process" else set())
        if self.formula_plot is not None:
            self.formula_plot.check_spec(self)
            available.add("view")
        elif not self.controls:
            raise ValueError("Custom visualizations require a declared learning control")
        if len(ids) != len(self.controls) or any(not set(g.control_ids) <= available for g in self.goals):
            raise ValueError("Each learning goal must reference existing unique controls")
        if self.kind == "process" and self.timeline is None:
            raise ValueError("A process requires a seekable timeline")
        if self.kind == "state" and self.timeline is not None:
            raise ValueError("A visualization with a timeline is a process")
        validate_model_spec(self)
        return self


class PlannedInteractiveVisualSpec(InteractiveVisualSpec):
    # Historical resources remain readable; every new plan, including edits, needs a model.
    content_model: VisualContentModel


class VisualSource(VisualModel):
    image_ids: list[str] = Field(default_factory=list, max_length=24)
    html: str = Field(max_length=100_000)
    css: str = Field(default="", max_length=50_000)
    javascript: str = Field(min_length=1, max_length=150_000)
    explanation: str = Field(min_length=1, max_length=2400)
    coverage: list[ContentBinding] = Field(default_factory=list, max_length=104)


class InteractiveVisualArtifact(VisualModel):
    version: Literal["1.0", "1.1", "1.3"] = "1.0"
    runtime_version: Literal["1.0"] = "1.0"
    spec: InteractiveVisualSpec
    source: VisualSource
    runtime_javascript: str = Field(min_length=1, max_length=200_000)
    runtime_css: str = Field(default="", max_length=50_000)
    vendor_javascript: str = Field(default="", max_length=2_500_000)
    preview_png: str = Field(default="", max_length=4_000_000)
    layout_notes: list[Literal["narrow_overflow"]] = Field(default_factory=list, max_length=1)
    # Only images actually retained in the visualization enter the course package.
    images: dict[str, str] = Field(default_factory=dict, max_length=24)

    @model_validator(mode="after")
    def validate_content_version(self):
        if (self.version == "1.3") != (self.spec.formula_plot is not None):
            raise ValueError("A declarative formula plot requires interactive resource version 1.3")
        if self.version in {"1.1", "1.3"}:
            if self.spec.content_model is None:
                raise ValueError("Interactive resource 1.1 requires a content model")
            validate_bindings(self.spec, self.source.coverage)
        elif self.spec.content_model is not None or self.source.coverage:
            raise ValueError("Modeled interactive content requires resource version 1.1")
        return self

    @field_validator("preview_png")
    @classmethod
    def validate_preview(cls, value):
        if value:
            try:
                raw = base64.b64decode(value, validate=True)
            except ValueError as error:
                raise ValueError("Interactive preview must be a base64 PNG") from error
            if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("Interactive preview must be a PNG")
        return value
