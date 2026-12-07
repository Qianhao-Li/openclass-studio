"""Retain reviewed local figures in the RIDOC turn that owns the board write."""

from dataclasses import replace
from functools import lru_cache
import hashlib
import os
from pathlib import Path

from .interactive_visuals.assets import artifact_bytes
from .interactive_visuals.components import ComponentArtifact
from .staged_board_assets import current_staged_board_assets


def redraw_enabled(owner):
    stage = current_staged_board_assets()
    return bool(stage and stage.owner_user_id == owner and
                os.getenv("OPENCLASS_BOARD_GENUI_ENABLED", "true").casefold() in {"1", "true", "yes"})


@lru_cache(maxsize=3)
def _viewer(engine):
    directory = Path(__file__).resolve().parents[4] / ".cache/interactive-visuals/components"
    raw = (directory / (engine + ".js")).read_bytes()
    return hashlib.sha256(raw).hexdigest(), raw


class SourceFigurePlacement:
    def __init__(self, nodes, owner):
        self.owner = owner
        self.groups = {}

    def place(self, item, index):
        group = item.visual_group_id
        if self.groups.get(item.covering_visual_group_id) == "":
            return "covered_by_original_page", None
        if group and group in self.groups:
            return self.groups[group], None
        if not item.reviewed_redraw or not redraw_enabled(self.owner):
            if group:
                self.groups[group] = ""
            return "", None
        figure = item.reviewed_redraw
        if figure.form == "table":
            from .board_visual_insertion import _table_node
            node = _table_node(replace(item, table_data=figure.data["rows"], caption=figure.title))
        else:
            spec = figure.component()
            try:
                script, raw = _viewer(spec.engine)
            except FileNotFoundError:
                if group:
                    self.groups[group] = ""
                return "", None
            artifact = ComponentArtifact(spec=spec, dependencies={"script": script})
            encoded = artifact_bytes(artifact)
            digest = hashlib.sha256(encoded).hexdigest()
            current_staged_board_assets().figure_payloads[digest] = {digest: encoded, script: raw}
            node = {"type": "interactiveVisualBlock", "attrs": {
                "componentId": item.component_id, "artifactHash": digest, "title": spec.title, "height": 360}}
        if group:
            self.groups[group] = "redraw"
        return "redraw", node
