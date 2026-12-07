"""Inspect the script-free compiled scene in an isolated browser before semantic review."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess


def inspect_scene(html, view, panel_count, *, images):
    root = Path(__file__).resolve().parents[5]
    request = json.dumps({"html": html, "view": view, "panel_count": panel_count, "images": images})
    run = subprocess.run(["node", str(root / "scripts/inspect-concept-scene.mjs")], cwd=root,
                         input=request, text=True, capture_output=True, timeout=35)
    if run.returncode:
        raise ValueError("Could not inspect the generated teaching scene")
    return json.loads(run.stdout)
