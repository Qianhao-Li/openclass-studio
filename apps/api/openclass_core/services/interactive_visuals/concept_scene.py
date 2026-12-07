"""Compile inert, reusable glyphs and labelled states into a portable course component."""
from __future__ import annotations

import math
from html import escape
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .components import ComponentSpec

Label = Annotated[str, Field(min_length=1, max_length=90)]
Coordinate = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]
Position = tuple[Coordinate, Coordinate]
Tone = Literal["blue", "teal", "orange", "purple", "red", "slate"]
COLORS = {
    "blue": "#2563a6", "teal": "#127463", "orange": "#a85512",
    "purple": "#7454a2", "red": "#b64446", "slate": "#516374",
}


class SceneData(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Part(SceneData):
    label: str = Field(default="", max_length=48)
    x: float = Field(ge=-2, le=2)
    y: float = Field(ge=-2, le=2)
    r: float = Field(gt=0, le=1.5)
    color: Tone


class Symbol(SceneData):
    id: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,31}$")
    label: Label
    short: str = Field(default="", max_length=12)
    shape: Literal["circle", "box", "ring", "group"] = "circle"
    color: Tone = "blue"
    parts: list[Part] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def has_geometry(self):
        if self.shape == "group" and not self.parts:
            raise ValueError("A composite glyph needs at least one visible part")
        return self


class PlacedSymbol(SceneData):
    symbol: str
    at: Position
    size: float = Field(default=14, ge=3, le=24)
    angle: float = Field(default=0, ge=-360, le=360)
    show_label: bool = True


class Arrow(SceneData):
    start: Position
    end: Position
    label: Label
    via: Position | None = None
    label_at: Position | None = None
    color: Tone = "slate"

    @model_validator(mode="after")
    def has_direction(self):
        if self.start == self.end or self.via == self.end:
            raise ValueError("Give each arrow a visible direction")
        return self


class Boundary(SceneData):
    label: Label
    start: Position
    end: Position

    @model_validator(mode="after")
    def encloses_area(self):
        if any(lo >= hi for lo, hi in zip(self.start, self.end)):
            raise ValueError("A boundary needs distinct upper-left and lower-right corners")
        return self


class Panel(SceneData):
    label: Label
    caption: str = Field(min_length=1, max_length=360)
    objects: list[PlacedSymbol] = Field(min_length=1, max_length=80)
    arrows: list[Arrow] = Field(default_factory=list, max_length=20)
    regions: list[Boundary] = Field(default_factory=list, max_length=4)


def _xy(at: Position) -> tuple[float, float]:
    return 32 + at[0] * 2.56, 24 + at[1] * 1.36


def _glyph(symbol: Symbol, placed: PlacedSymbol) -> str:
    x, y = _xy(placed.at)
    size, tone = placed.size, COLORS[symbol.color]
    if symbol.shape == "box":
        base = f'<rect x="{-size:g}" y="{-size*.75:g}" width="{2*size:g}" height="{size*1.5:g}" rx="4"/>'
    elif symbol.shape == "group":
        base = ""
    else:
        base = f'<circle r="{size:g}"' + (' fill="none"' if symbol.shape == "ring" else "") + "/>"
    parts = "".join(
        f'<circle cx="{p.x*size:g}" cy="{p.y*size:g}" r="{p.r*size:g}" fill="{COLORS[p.color]}" fill-opacity=".88" stroke="white" stroke-width=".8"><title>{escape(p.label)}</title></circle>'
        for p in symbol.parts
    )
    name = symbol.short or (symbol.label if len(symbol.label) <= 5 else "")
    text = (f'<text fill="{tone}" class="object-name" y="4">{escape(name)}</text>'
            if name and placed.show_label else "")
    return (f'<g transform="translate({x:g} {y:g})"><title>{escape(symbol.label)}</title>'
            f'<g transform="rotate({placed.angle:g})" fill="{tone}" fill-opacity=".14" stroke="{tone}" stroke-width="1.7">'
            f'{base}{parts}</g>{text}</g>')


def _arrow(arrow: Arrow, number: int) -> tuple[str, str]:
    (x1, y1), (x2, y2) = _xy(arrow.start), _xy(arrow.end)
    cx, cy = _xy(arrow.via) if arrow.via else (x1, y1)
    path = f'M{x1:g},{y1:g} ' + (f'Q{cx:g},{cy:g} ' if arrow.via else 'L') + f'{x2:g},{y2:g}'
    angle = math.degrees(math.atan2(y2-cy, x2-cx))
    # A small in-line key lets long relationship names wrap below the drawing.
    short = len(arrow.label.encode("utf-8")) <= 24
    key = escape(arrow.label) if short else str(number)
    if arrow.label_at:
        lx, ly = _xy(arrow.label_at)
    else:
        lx, ly = ((x1 + 2*cx + x2)/4, (y1 + 2*cy + y2)/4) if arrow.via else ((x1+x2)/2, (y1+y2)/2)
        ly -= 7
    color = COLORS[arrow.color]
    svg = (f'<g><title>{escape(arrow.label)}</title><path d="{path}" fill="none" stroke="{color}" stroke-width="2.2"/>'
           f'<path d="M0,0 L-8,-3.5 L-8,3.5 Z" transform="translate({x2:g} {y2:g}) rotate({angle:g})" fill="{color}"/>'
           f'<text class="relation" fill="{color}" x="{lx:g}" y="{ly:g}">{key}</text></g>')
    return svg, "" if short else f'<li value="{number}">{escape(arrow.label)}</li>'


def _panel(panel: Panel, symbols: dict[str, Symbol], i: int) -> str:
    shapes, keys = [], []
    for r in panel.regions:
        (x, y), (ex, ey) = _xy(r.start), _xy(r.end)
        shapes.append(f'<g><rect x="{x:g}" y="{y:g}" width="{ex-x:g}" height="{ey-y:g}" rx="5" '
                      f'fill="none" stroke="#586574" stroke-dasharray="5 3"/><text class="region" x="{x:g}" y="{y-3:g}">{escape(r.label)}</text></g>')
    shapes.extend(_glyph(symbols[p.symbol], p) for p in panel.objects)
    for number, arrow in enumerate(panel.arrows, 1):
        svg, key = _arrow(arrow, number)
        shapes.append(svg)
        if key:
            keys.append(key)
    captions = "<ol>" + "".join(keys) + "</ol>" if keys else ""
    return (f'<figure class="panel p{i}"><h3>{escape(panel.label)}</h3>'
            f'<svg role="img" aria-labelledby="title{i} desc{i}" viewBox="0 0 320 184"><title id="title{i}">{escape(panel.label)}</title>'
            f'<desc id="desc{i}">{escape(panel.caption)}</desc>{"".join(shapes)}</svg>{captions}'
            f'<figcaption>{escape(panel.caption)}</figcaption></figure>')


_CSS = """
*{box-sizing:border-box}body{margin:0;padding:8px;color:#203246;background:white;font:15px/1.55 system-ui,sans-serif}
main{max-width:100%}.legend{display:flex;gap:.4em 1.1em;flex-wrap:wrap;margin:.5em 0;color:#3a4959;font-size:.9em}
.legend span{display:inline-flex;align-items:center;gap:.35em}.key{display:inline-block;width:.7em;height:.7em;border-radius:50%}
.panels{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr));gap:.65em}
figure{margin:0;padding:8px;border:1px solid #c7d2de;border-radius:8px;min-width:0;overflow-wrap:anywhere}
h3{font-size:1em;margin:0}svg{display:block;width:100%;height:auto;max-height:300px}
svg text{font:12px system-ui,sans-serif;text-anchor:middle}.object-name{font-weight:650}
svg .relation,svg .region{paint-order:stroke;stroke:white;stroke-width:3px;stroke-linejoin:round}
svg .region{text-anchor:start;fill:#485868;font-size:10px}figcaption{margin-top:.15em}
ol{padding-inline-start:1.55em;font-size:.9em}.choice{position:absolute;width:1px;height:1px;clip-path:inset(50%)}
label{display:inline-block;margin:2px 4px 8px 0;padding:3px 10px;border:1px solid #a7b5c4;border-radius:5px;cursor:pointer}
.choice:checked+label{background:#e6f0fa;border-color:#2563a6;color:#174978;font-weight:bold}
.choice:focus-visible+label{outline:2px solid #2563a6;outline-offset:2px}.switch .panel{display:none}
@media print{.switch .panels .panel{display:block!important}.choice,label{display:none}}
"""


class ConceptScene(SceneData):
    title: Label
    description: str = Field(min_length=1, max_length=600)
    view: Literal["compare", "switch"] = "compare"
    symbols: list[Symbol] = Field(min_length=1, max_length=16)
    panels: list[Panel] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def consistent_views(self):
        ids = {s.id for s in self.symbols}
        if len(ids) != len(self.symbols) or len({p.label for p in self.panels}) != len(self.panels):
            raise ValueError("Symbol IDs and panel titles must be distinct")
        used = {o.symbol for p in self.panels for o in p.objects}
        if used != ids:
            raise ValueError("Define each used symbol once and use every defined symbol")
        if self.view == "switch":
            if len(self.panels) < 2:
                raise ValueError("A switch needs two observable cases")
            visuals = {p.model_dump_json(exclude={"label", "caption"}) for p in self.panels}
            if len(visuals) != len(self.panels):
                raise ValueError("Switching cases must change the depicted relationships")
        return self

    def component(self) -> ComponentSpec:
        symbols = {s.id: s for s in self.symbols}
        entries = dict.fromkeys((s.label, s.color) for s in self.symbols)
        entries.update(dict.fromkeys((p.label, p.color) for s in self.symbols for p in s.parts if p.label))
        legend = "".join(f'<span><i class="key" style="background:{COLORS[color]}"></i>{escape(name)}</span>' for name, color in entries)
        controls, rules = [], []
        if self.view == "switch":
            for i,p in enumerate(self.panels):
                controls.append(f'<input class="choice" type="radio" name="view" id="v{i}"' + (' checked' if i == 0 else '') +
                                f'><label for="v{i}">{escape(p.label)}</label>')
                rules.append(f'#v{i}:checked~.panels>.p{i}{{display:block}}')
        panels = "".join(_panel(p, symbols, i) for i,p in enumerate(self.panels))
        html = ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<style>{_CSS}{"".join(rules)}</style></head><body><main class="{self.view}" data-oc-readout="" aria-label="{escape(self.title, quote=True)}">'
                f'<div class="legend">{legend}</div>{"".join(controls)}<div class="panels">{panels}</div></main></body></html>')
        return ComponentSpec(title=self.title, description=self.description, purpose=self.description,
                             engine="mcp-app", payload={"html": html, "allowedTools": []})
