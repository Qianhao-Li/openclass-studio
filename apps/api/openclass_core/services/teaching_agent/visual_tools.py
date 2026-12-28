"""Presentation authoring tools. Only data and checked lesson resources cross this boundary."""

from __future__ import annotations

import json
import re
import subprocess
from typing import Literal

from pydantic import Field, ValidationError

from openclass_core.services.interactive_visuals import composition_author as oc
from openclass_core.services.interactive_visuals.presentation_intent import ordinal, section_level
from .classroom_board import BoardAction, Write
from .workspace import Input


class Figure(Input):
    title: str = Field(min_length=1, max_length=180)
    purpose: str = Field(min_length=1, max_length=600, description="The observation that this contributes")
    description: str = Field(min_length=1, max_length=1200, description="How to read or operate it")


class Composition(Figure):
    engine: Literal["json-render"]
    payload_json: str = Field(
        min_length=2,
        max_length=100000,
        description="JSON encoding curve, wave, tree, bars or an OC element tree",
    )


class Experiment(Figure):
    engine: Literal["experiment"]
    missing_behavior: str = Field(
        min_length=1, max_length=500, description="Specific necessary rule beyond registered tools"
    )
    rules: str = Field(
        min_length=1,
        max_length=4200,
        description="Grounded initial state, transitions, invariants and observable checks. No code.",
    )


class Guide(Input):
    topic: Literal[
        "overview", "layout", "diagram", "text", "math", "values", "controls", "media", "all", "openui"
    ] = "overview"


class Revise(BoardAction):
    component_id: str = Field(min_length=1, max_length=160, description="Copy the unique ID from read_board")
    state_json: str = Field(
        default="", max_length=5000, description="JSON object of existing initial values to change"
    )
    description: str | None = Field(
        default=None,
        min_length=1,
        max_length=1200,
        description="With state_json, keep the caption consistent with the new defaults. Prefer an invariant explanation.",
    )
    replacement: Composition | None = Field(
        default=None, description="Complete replacement only for structural changes. Preserve unrelated data."
    )


class Compose(Write):
    figure: Composition


class ComposeOrModel(Write):
    figure: Composition | Experiment


def offer(work, illustration, *, experiments, native):
    work.visual_reads = {}
    work.tools["illustrate"] = (
        illustration,
        "Insert one visual after its accompanying Markdown. "
        "Use a json-render data object encoded in figure.payload_json for reusable displays."
        + (" Use experiment with written rules for unmet behaviour only." if experiments else "")
        + (" For explicit OpenUI, supply figure.program instead." if native else ""),
    )
    work.tools["visual_guide"] = (
        Guide,
        "Look up a family of board components and supported properties before composing.",
    )
    work.tools["revise_visual"] = (
        Revise,
        "Update a read json-render figure in place. Supply state_json OR replacement.",
    )
    work.instruction += (
        "\n"
        + oc.SELECTION
        + """
For an authorized lesson, actively illustrate important observable relationships beside the relevant text,
even when the user did not name a component. You can mix write and illustrate calls in reading order.
When choosing each view, consider what the learner could change, what should visibly respond and what
that would explain. If exploring a boundary, varying a parameter, revealing a construction or switching
cases helps the learner discover the rule, build that interaction in the first illustration. Prefer one
meaningful control over separate snapshots. Keep a clear static view for lookup or direct comparison.
Preserve the given problem and its solution. Keep observations fixed; label hypothetical changes and
make the original case easy to restore. Bind the visible effect and any changing readout to the same input.
Use exact critical values when available. Keep labels clear of lines and legible on a narrow board.
As you continue the explanation, if a concrete need to manipulate a just-drawn static figure emerges,
you may read and revise that single figure in place within scope. No routine review pass. Keep a useful
original if an optional enhancement fails; do not repeat it or escalate it to a custom experiment.
For a single interactive figure, include the teaching point in markdown, then attach figure
{title,purpose,description,engine:"json-render",payload_json:...} to illustrate. Don't output JSON in Markdown.
For modifications read_board first and match a unique component_id. read_board(visual_id=...) gives its full
data. Use revise_visual to change its defaults or replace only that block. Ask if the target is ambiguous.
Write an invariant caption for controls. State current values in bound readouts, and in prose describe
explicit parameter examples rather than tying a worked solution to an initial setting. When using
state_json review the caption, supplying description if prior constants occur. Keep related text
consistent within the allowed scope. If text must stay unchanged, mention the prior case in chat.
In read_board Markdown, doubled backslashes in table cells can encode a single LaTeX backslash.
Do not rewrite a correct equation solely to change this escaping.
"""
        + oc.QUICK
    )
    if experiments:
        work.instruction += """
For a labelled solid needing connected edges or faces that rotate together, prefer one experiment
on first insertion. OCPlane is flat and OCCloud only shows points. In missing_behavior identify the
spatial relationship to inspect. In rules request a 3D scene, give grounded vertex coordinates or
constraints, edges and a useful reveal (e.g. a section or auxiliary lines). The host provides drag/touch
orbit, zoom and reset. Keep the proof readable independently. If optional 3D fails, continue with a
faithful projection and the solution; describe only the interactions actually delivered.
"""
    else:
        work.instruction += "\nCustom simulation is unavailable in this turn. Explain any essential gap."


def guide(data):
    if data.topic == "overview":
        return {"syntax": oc.QUICK, "groups": {group: info[0] for group, info in oc.GROUPS.items()}}
    if data.topic not in oc.GROUPS and data.topic != "all":
        return {"error": "This guide is unavailable."}
    return {"syntax": oc.guide([] if data.topic == "all" else ["layout", "text", data.topic])}


def _blocks(doc):
    return [
        node.get("attrs", {})
        for node in doc.content_json.get("content", [])
        if node.get("type") == "interactiveVisualBlock"
    ]


def read(work, visual_id=""):
    from .classroom_visual import load_spec

    result = []
    items = _blocks(work.document)
    for attrs in items:
        key = attrs.get("componentId")
        if not key or (visual_id and key != visual_id):
            continue
        entry = {"component_id": key, "title": attrs.get("title")}
        result.append(entry)
        try:
            spec = load_spec(work, attrs["artifactHash"])
        except (KeyError, ValueError, OSError):
            continue
        if getattr(spec, "engine", None) != oc.ENGINE or not oc.is_oc(spec.payload):
            continue
        if getattr(spec, "media", None) or getattr(spec, "datasets", None):
            continue
        info = oc.summary(spec.payload)
        entry.update(
            engine=oc.ENGINE,
            controls=info["controls"][:16],
            components=info["components"],
            description=spec.description,
            timeline=info["timeline"],
        )
        if "revise_visual" in work.tools:
            work.visual_reads[key] = attrs["artifactHash"]
            entry["editable"] = True
        if visual_id:
            entry["payload"] = spec.payload
        else:
            entry["defaults"] = {
                k: v
                for k, v in spec.payload.get("state", {}).items()
                if isinstance(v, (int, float, bool)) or isinstance(v, str) and len(v) <= 100
            }
    if visual_id and len(result) != 1:
        return {"error": "Read a unique visual from the current board."}
    return {"visuals": result} if result else {}


def _permission(policy, labels, blocks, pos, media):
    if not policy or not policy.permitted or policy.plain_document:
        return False
    headings = [(i, node) for i, node in enumerate(blocks) if node.get("type") == "heading"]
    rank = section_level([h.get("attrs", {}).get("level", 1) for _, h in headings])
    section = 0
    for i, h in headings:
        if i >= pos:
            break
        if h.get("attrs", {}).get("level", 1) == rank:
            section = ordinal("".join(n.get("text", "") for n in h.get("content", ()))) or section + 1
    return policy.allows_section(section) and policy.for_section(section).permits_fragment(labels, media)


def checked(work, fig, blocks, pos, *, markdown=""):
    from . import classroom_visual as host

    policy = host.policy_for(work)
    labels = [fig.title, fig.purpose, fig.description]
    if isinstance(fig, Experiment):
        if not host.experiments_available(work) or not _permission(
            policy, [*labels, fig.missing_behavior, fig.rules], blocks, pos, {"chart", "interactive"}
        ):
            raise ValueError("A custom experiment is unavailable for this part of the document.")
        return host.experiment(work, fig, markdown)
    if not isinstance(fig, Composition):
        raise ValueError("Unsupported lesson figure.")
    if not oc.enabled() or not _permission(policy, labels, blocks, pos, {"chart"}):
        raise ValueError("This presentation is disabled or outside the requested section.")
    raw = json.loads(fig.payload_json)
    payload = oc.compile_payload(raw, fig.title)
    media = oc.media_for(payload)
    if not _permission(policy, [*labels, fig.payload_json], blocks, pos, media):
        raise ValueError("A presentation constraint excludes this display.")
    return host.compose(work, fig, payload)


def references_previous_value(description, state, changes):
    """Flag potentially stale captions. Never edit prose by replacing digits."""
    for name, value in changes.items():
        previous = state[name]
        if previous == value or type(previous) not in (str, int, float):
            continue
        if isinstance(previous, str):
            if previous.strip() and previous in description:
                return True
        elif re.search(r"(?<![\d.])" + re.escape(str(previous)) + r"(?!\d|\.\d)", description):
            return True
    return False


def revise(work, data, blocks):
    from .classroom_visual import load_spec

    matches = [
        (i, n["attrs"])
        for i, n in enumerate(blocks)
        if n.get("type") == "interactiveVisualBlock"
        and n.get("attrs", {}).get("componentId") == data.component_id
    ]
    if len(matches) != 1 or work.visual_reads.get(data.component_id) != matches[0][1].get("artifactHash"):
        return "Read the current visual first and choose one unique component_id."
    if bool(data.state_json) == bool(data.replacement):
        return "Supply either state_json or replacement."
    if data.description is not None and data.replacement:
        return "Provide the caption inside replacement."
    pos, attrs = matches[0]
    try:
        old = load_spec(work, attrs["artifactHash"])
        if getattr(old, "engine", None) != oc.ENGINE or not oc.is_oc(old.payload):
            return "This visual requires its original editor."
        fig = data.replacement
        if data.state_json:
            state = old.payload.get("state", {})
            changes = json.loads(data.state_json)
            if not isinstance(changes, dict) or not changes or not changes.keys() <= state.keys():
                return "Change only existing state keys. For new controls, use replacement."
            if (
                data.description is None or data.description == old.description
            ) and references_previous_value(old.description, state, changes):
                return (
                    "The figure description mentions a previous value. Supply a revised description together "
                    "with state_json, preserving unrelated facts and labeling any fixed worked example."
                )
            payload = {**old.payload, "state": {**state, **changes}}
            fig = Composition(
                title=old.title,
                description=data.description or old.description,
                purpose=old.purpose,
                engine=oc.ENGINE,
                payload_json=json.dumps(payload, ensure_ascii=False),
            )
        key = checked(work, fig, blocks, pos)
        if key == attrs["artifactHash"]:
            return "The visual is unchanged."
        attrs.update(artifactHash=key, title=fig.title)
        work.visual_change = {"description": fig.description}
        if data.state_json:
            work.visual_change.update(
                changed_defaults=changes,
                scope="Only this figure was changed. Check any separate worked example.",
            )
        return None
    except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired, RecursionError) as exc:
        return issue(exc)


def issue(exc):
    from openclass_core.services.codex_app_server import CodexTurnCancelledError

    if isinstance(exc, CodexTurnCancelledError):
        raise exc
    if isinstance(exc, ValidationError):
        return "Invalid visual fields: " + ", ".join(".".join(map(str, e["loc"])) for e in exc.errors()[:4])
    if isinstance(exc, ValueError):
        return "Cannot use that visual. " + str(exc)[:350]
    return "The visual did not pass verification. Preserve the explanation and report the missing behaviour."
