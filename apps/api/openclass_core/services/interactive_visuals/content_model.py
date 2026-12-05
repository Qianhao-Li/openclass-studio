"""Inspectable subject matter and process graphs, independent of rendering or discipline."""
from __future__ import annotations

import math
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,47}$")]
Text = Annotated[str, Field(min_length=1, max_length=1200)]
Value = str | bool | FiniteFloat | list[FiniteFloat] | list[str]


class ContentSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ContentElement(ContentSchema):
    id: Identifier
    label: Annotated[str, Field(min_length=1, max_length=160)]
    description: Text
    rule: Text = Field(description="Definition, relationship, equation or algorithm, including units and applicability.")


class ProcessStage(ContentSchema):
    id: Identifier
    label: Annotated[str, Field(min_length=1, max_length=160)]
    initial_state: Text
    evolution: Text
    exit_condition: Text
    terminal: bool = False


class ProcessTransition(ContentSchema):
    id: Identifier
    from_stage: Identifier
    to_stage: Identifier
    condition: Text
    handoff: Text = Field(description="State carried into the next stage, including continuity and any explicit jump/update.")


class ParameterSetting(ContentSchema):
    id: Identifier
    value: str | bool | FiniteFloat


class ExpectedObservation(ContentSchema):
    key: Identifier
    value: Value
    absolute_tolerance: Annotated[FiniteFloat, Field(ge=0)] = 1e-7
    relative_tolerance: Annotated[FiniteFloat, Field(ge=0, le=.05)] = 1e-6


class ContentProbe(ContentSchema):
    id: Identifier
    covers: list[Identifier] = Field(min_length=1, max_length=48)
    time: Annotated[FiniteFloat, Field(ge=0)] = 0
    parameters: list[ParameterSetting] = Field(default_factory=list, max_length=16)
    active_stages: list[Identifier] = Field(default_factory=list, max_length=24)
    transition_id: str = ""
    side: Literal["none", "before", "after"] = "none"
    reference: Text = Field(description="Independent derivation or source fact for the expected values; not a value copied from generated code.")
    expectations: list[ExpectedObservation] = Field(min_length=1, max_length=24)


class VisualContentModel(ContentSchema):
    version: Literal["1.0"] = "1.0"
    detail: Literal["compact", "detailed"]
    scope: Text
    elements: list[ContentElement] = Field(min_length=1, max_length=32)
    stages: list[ProcessStage] = Field(default_factory=list, max_length=24)
    transitions: list[ProcessTransition] = Field(default_factory=list, max_length=48)
    initial_stages: list[Identifier] = Field(default_factory=list, max_length=24)
    termination: str = Field(default="", max_length=1200)
    limitations: list[str] = Field(default_factory=list, max_length=12)
    probes: list[ContentProbe] = Field(min_length=1, max_length=96)

    @property
    def content_ids(self) -> set[str]:
        return {item.id for item in [*self.elements, *self.stages, *self.transitions]}

    @model_validator(mode="after")
    def validate_graph_and_coverage(self):
        ids = [item.id for item in [*self.elements, *self.stages, *self.transitions]]
        if len(ids) != len(set(ids)) or len({p.id for p in self.probes}) != len(self.probes):
            raise ValueError("Content and probe identifiers must be unique")
        stages = {stage.id: stage for stage in self.stages}
        edges = {edge.id: edge for edge in self.transitions}
        if self.stages:
            if not self.initial_stages or not set(self.initial_stages) <= stages.keys() or not self.termination.strip():
                raise ValueError("A process needs valid initial stages and an explicit termination or display horizon")
            for edge in self.transitions:
                if edge.from_stage not in stages or edge.to_stage not in stages:
                    raise ValueError("A transition references an unknown stage")
                if stages[edge.from_stage].terminal:
                    raise ValueError("A terminal stage cannot have an outgoing transition")
            for stage in self.stages:
                if not stage.terminal and not any(e.from_stage == stage.id for e in self.transitions):
                    raise ValueError("Every nonterminal stage needs an outgoing transition")
            reached = set(self.initial_stages)
            while True:
                expanded = reached | {e.to_stage for e in self.transitions if e.from_stage in reached}
                if expanded == reached:
                    break
                reached = expanded
            if reached != stages.keys():
                raise ValueError("Every stage must be reachable from an initial stage")
        elif self.transitions or self.initial_stages:
            raise ValueError("Static content cannot declare process edges or entry stages")
        covered, visited = set(), set()
        for probe in self.probes:
            if not set(probe.covers) <= self.content_ids or not set(probe.active_stages) <= stages.keys():
                raise ValueError("A probe references unknown content or stages")
            if self.stages and not probe.active_stages:
                raise ValueError(f"A process probe must identify its active stages: {probe.id}, expected IDs from {list(stages)}")
            if len({p.id for p in probe.parameters}) != len(probe.parameters):
                raise ValueError("A probe cannot set a parameter twice")
            if len({e.key for e in probe.expectations}) != len(probe.expectations):
                raise ValueError("A probe cannot assert an observation twice")
            if probe.transition_id:
                edge = edges.get(probe.transition_id)
                if edge is None or probe.side == "none" or edge.id not in probe.covers:
                    raise ValueError("Transition probes must identify an edge, side and coverage")
                required = edge.from_stage if probe.side == "before" else edge.to_stage
                if required not in probe.active_stages:
                    raise ValueError("A transition probe must observe the appropriate adjoining stage")
            elif probe.side != "none":
                raise ValueError("A boundary side requires a transition")
            covered.update(probe.covers)
            visited.update(probe.active_stages)
        if covered != self.content_ids or visited != stages.keys():
            missing = sorted(self.content_ids - covered)
            unvisited = sorted(stages.keys() - visited)
            raise ValueError(
                f"Every element, stage and transition needs probe coverage. "
                f"Missing probe covers: {missing}. Missing active stages: {unvisited}."
            )
        if self.detail == "compact" and (len(self.stages) > 2 or len(self.transitions) > 1 or len(self.probes) > 6):
            raise ValueError("Multi-stage or branching models require detailed planning. "
                             "Set detail to detailed when there are over 2 stages, 1 transition or 6 probes.")
        return self


class ContentBinding(ContentSchema):
    content_id: Identifier
    selector: Annotated[str, Field(min_length=1, max_length=180)]
    observation_keys: list[Identifier] = Field(min_length=1, max_length=12)


def validate_model_spec(spec) -> None:
    model = spec.content_model
    if model is None:
        return  # Only the historical reader permits a missing model.
    if (spec.kind == "process") != bool(model.stages):
        raise ValueError("Process visualizations require stages; static visualizations describe structure")
    controls = {control.id: control for control in spec.controls}
    defaults = {key: c.default for key, c in controls.items()}
    scenarios = {}
    for probe in model.probes:
        if probe.time > (spec.timeline.duration if spec.timeline else 0):
            duration = spec.timeline.duration if spec.timeline else 0
            raise ValueError(f"A content probe lies outside the timeline: {probe.id} at {probe.time}, allowed 0 to {duration}")
        parameters = dict(defaults)
        for setting in probe.parameters:
            control = controls.get(setting.id)
            if control is None:
                raise ValueError("A content probe sets an unknown control")
            value = setting.value
            if control.kind == "range":
                if isinstance(value, bool) or not isinstance(value, (float, int)) or not control.minimum <= value <= control.maximum:
                    raise ValueError("A content probe sets an out-of-range value")
                step = (value - control.default) / control.step
                if value not in {control.minimum, control.maximum} and not math.isclose(step, round(step), abs_tol=1e-7):
                    raise ValueError("A content probe value is unreachable with the declared control step")
            elif control.kind == "toggle" and not isinstance(value, bool):
                raise ValueError("A content probe must set a boolean toggle")
            elif control.kind == "select" and value not in control.options:
                raise ValueError(f"A content probe sets an unknown option: {probe.id} sets {setting.id} to {value!r}; allowed {control.options!r}")
            parameters[setting.id] = value
        scenarios[probe.id] = parameters
    for edge in model.transitions:
        before = [p for p in model.probes if p.transition_id == edge.id and p.side == "before"]
        after = [p for p in model.probes if p.transition_id == edge.id and p.side == "after"]
        if not any(scenarios[a.id] == scenarios[b.id] and a.time < b.time for a in before for b in after):
            raise ValueError("Every transition needs ordered before/after probes under the same parameters")


def validate_bindings(spec, bindings: list[ContentBinding]) -> None:
    model = spec.content_model
    if model is None:
        return
    if {b.content_id for b in bindings} != model.content_ids or len(bindings) != len(model.content_ids):
        raise ValueError("Every content element, stage and transition needs one visible binding")
