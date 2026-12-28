"""Board capabilities shared by the lesson planner and the conversational teacher.

Compile data to a normal versioned json-render payload, never generated JS. The
component definitions and actual prop checks come from the same TypeScript build.
"""

from __future__ import annotations

from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess

from ..interface_locale import current_interface_locale

RUNTIME = Path(__file__).resolve().parents[5] / ".cache/interactive-visuals/components"
ENGINE = "json-render"

# This is teaching metadata only. Parameter types and membership of the registry
# are checked against the build, so authors cannot advertise non-renderable props.
GROUPS = {
    "layout": (
        "Arrange independent items or a shared drawing, including narrow views.",
        "Stack Row Grid Box Card Overlay Rail Scroll Spacer Stripe Divider Carousel",
    ),
    "text": (
        "Label an observation, cite or express math. Use native prose for standalone explanations.",
        "Text Strong Note Heading Label Badge Quote Code List Math Op Limit Ref Table",
    ),
    "values": (
        "Compare measured values on a common scale, distinguish ratings from amounts and fractions.",
        "Value Unit Metric MetricGrid Delta Interval ComparisonBar CompositionBar Rating UnitGrid "
        "Progress Track Fill Tick Indicator Arc Slot Legend Dot Icon Matrix",
    ),
    "controls": (
        "Let readers change a bound variable. Show its dependent effect and what stays fixed.",
        "Choice Select Tabs Input Entry Slider Button Toggle Check Fold Draggable Hotspot Timeline",
    ),
    "diagram": (
        "Plane draws a flat diagram, projection or cross-section. Its SVG layers cannot orbit a solid.",
        "Plane Layer Group Rect Circle Ellipse Path Line Arrow Region Polygon Polyline CircularArc "
        "Point Vector Pin Annotation Callout Node Edge Mesh Axis",
    ),
    "math": (
        "Surface and Cloud have a 3D camera for height fields and point sets. Wave includes playback.",
        "Curve Surface Cloud Wave",
    ),
    "media": (
        "Reference retained course media by key only. Do not infer URLs or unavailable assets.",
        "Image Focus Reserve Clip Sound Time",
    ),
}

CAPABILITY = (
    "Registered OpenClass composition for a function, binary tree, travelling wave, quantities, "
    "labelled drawing, or linked data and controls. Handles explicit motion and finite cases. "
    "Use a custom experiment only for missing behaviour such as event-based dynamics."
)
SELECTION = """Choose per observation, not per topic. Honour text-only, static and source constraints.
For solid geometry prefer a rotatable 3D model when changing viewpoint helps inspect spatial relations,
such as lines and planes, sections, distances or dihedral angles. Keep the given labels, proportions and
incidences fixed while orbiting. Start near the source view. A flat section can clarify a proof.
Prefer a clear 2D view when it suffices or reliable 3D is unavailable. Never infer lengths from perspective.
Keep or update a suitable existing figure. Use native prose for short explanations, a table for lookup.
Prefer registered json-render for functions, trees with empty slots, waves, comparisons and linked cases.
A moving diagram or slider alone never requires a custom program. Use experiment only for necessary
behaviour beyond registered views, such as event-dependent state transitions or a new solver. State
that missing behaviour and the grounded checks. Missing data is not a reason to invent a simulation.
Use the student's actual inputs. Place each figure with its explanation. Do not duplicate the same model."""

QUICK = """json-render payload_json encodes ONE of these objects. Give labels in the learner's language.
curve: {kind:"curve",formula:"a*x^2-1",x:[-3,3],y:[-4,5],parameters:[{name:"a",initial:1,min:-2,max:2,step:0.1}]}.
Use explicit multiplication, ^, pi and sqrt(2) instead of long decimals. For fixed curves omit parameters
and optionally give marks:[x1,x2] to evaluate.
tree: {kind:"tree",nodes:[{id:"a",label:"A",right:"b"},{id:"b",label:"B"}]}. Use left/right child IDs, omit missing slots.
wave: {kind:"wave",formula:"sin(x-t)",x:[0,12],y:[-1.5,1.5],duration:6.28}. x,t are model coordinates.
bars: {kind:"bars",unit:"s",rows:[{label:"A",value:2},{label:"B",value:3}]} for comparable quantities.
Or supply a flat OC tree {root,elements,state}. For a reveal, set state.show=false, give OCToggle
props {label:"…",value:{"$bindState":"/show"}} and set visible:{"$state":"/show","eq":true} on the
dependent element, outside its props. Use visual_guide for other bindings. Never send code or HTML.
Change the examples to match the task."""

GRAMMAR = """OC tree: root is an element id. elements maps ids to {type:"OC…",props:{...},children:[ids]}.
Use identifiers beginning with letters. Containers accept child IDs; put drawing elements inside OCPlane.
Declare state first in one top-level state object. Read {"$state":"/a"}, write control value {"$bindState":"/a"}.
Derived numeric value {"$computed":"calculate","args":{"formula":"m*v^2/2","m":{"$state":"/m"},"v":{"$state":"/v"}}}.
Optional visible:{"$state":"/mode","eq":"one"}. Optional repeat:{"statePath":"/rows","key":"id"} on a
container with nonempty rows; read {"$item":"field"} on its children. No arbitrary props, CSS, events or URLs.
One OCWave handles time. Never fake physical time. Use OCMath for TeX. OCTrack fractions are 0..1.
Color names: ink, muted, teal, blue, amber, red, violet. A changing input needs a visible dependent result."""


@lru_cache(maxsize=1)
def catalog():
    result = json.loads((RUNTIME / "oc-catalog.json").read_text(encoding="utf-8"))
    documented = ["OC" + name for _, names in GROUPS.values() for name in names.split()]
    if sorted(result) != sorted(documented):
        raise ValueError("The OpenClass component guide and installed viewer differ")
    return result


def enabled():
    return (
        os.getenv("OPENCLASS_BOARD_COMPOSITIONS_ENABLED", "true").casefold() in {"1", "true", "yes"}
        and (RUNTIME / "oc-catalog.json").is_file()
        and (RUNTIME / "oc-author.cjs").is_file()
    )


def _signature(schema):
    if isinstance(schema.get("type"), list):
        return "|".join(schema["type"])
    if "enum" in schema:
        return "|".join(map(str, schema["enum"]))
    if "anyOf" in schema:
        return "|".join(_signature(x) for x in schema["anyOf"])
    if "prefixItems" in schema:
        return "[" + ",".join(map(_signature, schema["prefixItems"])) + "]"
    if schema.get("type") == "object":
        required = schema.get("required", [])
        fields = [
            key + ("" if key in required else "?") + ":" + _signature(value)
            for key, value in schema.get("properties", {}).items()
        ]
        return "{" + (", ".join(fields) or "name:value") + "}"
    if schema.get("type") == "array":
        return _signature(schema.get("items") or {}) + "[]"
    return schema.get("type", "value")


def guide(groups=()):
    rows = [QUICK, GRAMMAR]
    definitions = catalog()
    for group in dict.fromkeys(groups or GROUPS):
        purpose, names = GROUPS[group]
        rows.append(group + " — " + purpose)
        for key in names.split():
            name = "OC" + key
            item = definitions[name]
            flags = [s for s in ("container", "control", "drawing") if item[s]]
            fields = item["props"]
            rows.append(
                name
                + (" " + " ".join(flags) if flags else "")
                + (" " + _signature(fields) if fields.get("properties") else " {}")
            )
    return "\n".join(rows)


def compile_payload(payload, title):
    if not enabled():
        raise ValueError("The composition viewer is unavailable")
    locale = current_interface_locale() or "en"
    raw = json.dumps(dict(payload=payload, title=title, locale=locale), ensure_ascii=False, allow_nan=False)
    if len(raw.encode("utf-8")) > 256 * 1024:
        raise ValueError("Shorten the composition")
    try:
        p = subprocess.run(
            ["node", "--max-old-space-size=128", str(RUNTIME / "oc-author.cjs")],
            input=raw,
            text=True,
            capture_output=True,
            timeout=8,
            env={"PATH": os.environ.get("PATH", os.defpath)},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Could not run the board validator") from exc
    if p.returncode:
        raise ValueError("Invalid OC data. " + (p.stderr[:340] if p.returncode == 1 else "Check the fields"))
    return json.loads(p.stdout)


def is_oc(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("elements"), dict):
        return False
    root = payload["elements"].get(payload.get("root")) if isinstance(payload.get("root"), str) else None
    return isinstance(root, dict) and str(root.get("type", "")).startswith("OC")


def summary(payload):
    """Preserve stable IDs across reloads, separately from translated labels."""
    controls, kinds, clock = [], [], False
    for key, item in payload["elements"].items():
        kind, props = item["type"], item["props"]
        if kind not in kinds:
            kinds.append(kind)
        if kind == "OCWave":
            clock = True
        value = props.get("value")
        if isinstance(value, dict) and "$bindState" in value:
            controls.append({"id": key, "label": props.get("label", key), "state": value["$bindState"]})
    return {"components": kinds, "controls": controls, "timeline": {"kind": "wave"} if clock else None}


def check_observations(payload, preview, *, process=False, adjustments=()):
    """A recipe's name alone cannot prove that the required controls work."""
    info = summary(payload)
    if not preview.get("viewports"):
        raise ValueError("Missing rendered viewport observations")
    if any(v.get("overflow") or v.get("invalid") for v in preview.get("viewports", ())):
        raise ValueError("Repair the component layout at both widths")
    gestures = preview.get("interactions", [])
    changed = {row.get("name") for row in gestures if row.get("name")}
    changed_curves = {g["name"] for g in gestures if g.get("name") and g.get("geometry_changed")}
    linked = {item["state"]: item["label"] for item in info["controls"] if isinstance(item["label"], str)}
    for el in payload["elements"].values():
        if el["type"] != "OCCurve":
            continue
        for arg in el["props"].get("parameters", {}).values():
            if (
                isinstance(arg, dict)
                and arg.get("$state") in linked
                and linked[arg["$state"]] not in changed_curves
            ):
                raise ValueError("Each adjustable parameter must move the curve")
    if process or info["timeline"]:
        if not info["timeline"] or not preview.get("playback"):
            raise ValueError("A process needs verifiable playback and changing intermediate states")
    if adjustments and len(changed) < len(adjustments):
        raise ValueError("Show a separate effect for each requested input")


def media_for(payload):
    media = {"chart"}
    elements = payload.get("elements", {})
    if not isinstance(elements, dict):
        raise ValueError("Expected an OC element map")
    for item in elements.values():
        kind = item.get("type") if isinstance(item, dict) else None
        if not isinstance(kind, str):
            raise ValueError("Expected an OC element type")
        if catalog().get(kind, {}).get("control") or kind in {
            "OCWave",
            "OCCloud",
            "OCSurface",
            "OCCarousel",
            "OCFocus",
        }:
            media.add("interactive")
        if kind in {"OCImage", "OCFocus", "OCClip", "OCSound"}:
            media.add("image")
    return media
