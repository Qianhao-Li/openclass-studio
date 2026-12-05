"""Portable declarative board content. Runtime dependencies are addressed by their bytes."""

from __future__ import annotations

import hashlib
import base64
import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationInfo, field_validator, model_validator
from .media import FORMATS, MAX_TOTAL, media_bytes

Engine = Literal[
    "openui",
    "json-render",
    "a2ui",
    "echarts",
    "markmap",
    "mermaid",
    "relations",
    "functions",
    "map",
    "media",
    "parameter",
    "activity",
    "tool-ui",
    "assistant-ui",
    "assistant-ui-spec",
    "slack",
    "adaptive-card",
    "infographic",
    "gpt-vis",
    "mcp-app",
    "dil",
    "apps-sdk-ui",
    "answer-ui",
]
CATALOG = "openclass-board/1"


@lru_cache(maxsize=1)
def _game_program():
    path = Path(__file__).with_name("static") / "game-calls.json"
    return re.compile(r"\b(?:" + "|".join(map(re.escape, json.loads(path.read_text()))) + r")\s*\(")


class ComponentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    title: str = Field(min_length=1, max_length=180)
    description: str = Field(min_length=1, max_length=1600)
    purpose: str = Field(min_length=1, max_length=600)
    engine: Engine
    payload: JsonValue
    catalog: Literal["openclass-board/1"] = CATALOG
    media: dict[str, dict[str, str]] = Field(default_factory=dict, max_length=24)
    datasets: dict[str, JsonValue] = Field(default_factory=dict, max_length=24)

    @field_validator("payload", mode="before")
    @classmethod
    def unwrap_renderer_input(cls, value, info: ValidationInfo):
        # A single named argument is equivalent to its native value. Other fields
        # may change the rendering and must not be discarded on import.
        engine = info.data.get("engine")
        if isinstance(value, dict) and engine == "mermaid" and "nodes" in value:
            from .diagram_input import flow_source
            return flow_source(value)
        if isinstance(value, dict) and engine == "markmap" and "label" in value:
            from .diagram_input import mindmap_source
            return mindmap_source(value)
        if not isinstance(value, dict) or len(value) != 1:
            return value
        key, inner = next(iter(value.items()))
        if engine == "echarts" and key == "option" and isinstance(inner, dict):
            return inner
        text_keys = {"mermaid": ("source", "code"), "markmap": ("source", "markdown"), "openui": ("program", "code")}
        if key in text_keys.get(engine, ()) and isinstance(inner, str):
            return inner
        return value

    @model_validator(mode="after")
    def validate_program(self):
        textual = self.engine in {"openui", "mermaid", "markmap", "answer-ui"}
        if textual and (not isinstance(self.payload, str) or not self.payload.strip()):
            raise ValueError("This renderer requires a nonempty program")
        if not textual and not isinstance(self.payload, dict):
            raise ValueError("This renderer requires a structured object")
        count = 0

        def visit(value, depth, node_limit):
            nonlocal count
            count += 1
            if depth > 40 or count > node_limit:
                raise ValueError("Board component exceeds the structural budget")
            if isinstance(value, dict):
                if {"__proto__", "constructor", "prototype"} & value.keys():
                    raise ValueError("Invalid board component property")
                for child in value.values():
                    visit(child, depth + 1, node_limit)
            elif isinstance(value, list):
                for child in value:
                    visit(child, depth + 1, node_limit)
            elif isinstance(value, float) and not math.isfinite(value):
                raise ValueError("Component numbers must be finite")

        visit(self.payload, 0, 20_000)
        # Rows queried by a component are retained data, independent of the size of its UI tree.
        count = 0
        visit(self.datasets, 0, 100_000)
        ordinary_datasets = self.datasets
        if self.engine == "mcp-app":
            from .portable_app import app_document_key, check_app_resource
            key = app_document_key(self.payload)
            if key is not None and key in self.datasets:
                check_app_resource(self.datasets[key])
                ordinary_datasets = {name: value for name, value in self.datasets.items() if name != key}
        if len(json.dumps(ordinary_datasets, ensure_ascii=False).encode()) > 1024 * 1024:
            raise ValueError("Retained datasets exceed one MiB")
        total = 0
        for name, item in self.media.items():
            if not name or len(name) > 512 or len(item.get("source", "")) > 2048:
                raise ValueError("Invalid media label or attribution")
            _, data = media_bytes(item.get("src", ""))
            total += len(data)
            if total > MAX_TOTAL:
                raise ValueError("Retained teaching media exceeds twelve MiB")
        if len(json.dumps(self.payload, ensure_ascii=False).encode()) > 256 * 1024:
            raise ValueError("Board component description exceeds 256 KiB")
        return self


class ComponentArtifact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["1.2"] = "1.2"
    spec: ComponentSpec
    # A component carries the exact offline viewer used when it was authored.
    dependencies: dict[Literal["script", "style", "boot", "start"], str] = Field(min_length=1, max_length=4)
    media_refs: dict[str, tuple[str, str, str]] = Field(default_factory=dict, max_length=24)
    dataset_refs: dict[str, str] = Field(default_factory=dict, max_length=24)
    preview_png: str = Field(default="", max_length=4_000_000)

    @model_validator(mode="after")
    def validate_dependencies(self):
        from .assets import HASH
        from .models import InteractiveVisualArtifact

        if "script" not in self.dependencies or not all(HASH.fullmatch(v) for v in self.resource_hashes()):
            raise ValueError("Invalid component dependency identity")
        scene_parts = self.dependencies.keys() & {"boot", "start"}
        if scene_parts:
            required = {"mcp-app": {"boot"}, "answer-ui": {"boot", "start"}, "openui-games": {"boot", "start"}}
            if scene_parts != required.get(runtime_name(self.spec)):
                raise ValueError("The archived child runtime requires its matching scripts")
        if any(mime not in FORMATS for _, mime, _ in self.media_refs.values()):
            raise ValueError("Invalid bundled media type")
        InteractiveVisualArtifact.validate_preview(self.preview_png)
        return self

    def resource_hashes(self):
        return {
            *self.dependencies.values(),
            *self.dataset_refs.values(),
            *(ref[0] for ref in self.media_refs.values()),
        }

    def resolved_spec(self, read):
        from .openui_record_keys import quote_record_keys

        def verified(digest):
            raw = read(digest)
            if raw is None or hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("A retained teaching resource failed its checksum")
            return raw

        media = {
            key: {
                "src": "data:" + mime + ";base64," + base64.b64encode(verified(digest)).decode(),
                "source": source,
            }
            for key, (digest, mime, source) in self.media_refs.items()
        }
        datasets = {key: json.loads(verified(digest)) for key, digest in self.dataset_refs.items()}
        return ComponentSpec.model_validate(
            {
                **self.spec.model_dump(),
                "payload": quote_record_keys(self.spec.payload) if self.spec.engine == "openui" else self.spec.payload,
                "media": {**self.spec.media, **media},
                "datasets": {**self.spec.datasets, **datasets},
            }
        )


def runtime_name(spec: ComponentSpec) -> str:
    if spec.engine == "openui" and _game_program().search(spec.payload):
        return "openui-games"
    if spec.engine == "json-render":
        data = spec.payload
        if isinstance(data.get("composition"), dict) and isinstance(data.get("clips"), list):
            return "json-render-timeline"
        elements = data.get("elements")
        root = data.get("root")
        if isinstance(elements, dict) and isinstance(root, str) and isinstance(elements.get(root), dict):
            if any(isinstance(item, dict) and item.get("type") == "RendererTabs" for item in elements.values()):
                return "json-render-vite"
            component = elements[root].get("type")
            families = {"Group": "three", "GaussianSplatViewer": "three", "Document": "pdf", "Frame": "image"}
            if isinstance(component,str) and component in families:
                return "json-render-" + families[component]
    if spec.engine != "tool-ui":
        return spec.engine
    name = spec.payload.get("component")
    if not isinstance(name, str) or not name.isascii() or not all(part.isalpha() and part.islower() for part in name.split("-")) or len(name) > 64:
        raise ValueError("Invalid Tool UI component name")
    return "tool-ui-" + name
