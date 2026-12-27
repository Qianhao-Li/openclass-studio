"""Pinned, locally executable lesson authoring parts of Qianhao-Li/openclass-course-skill."""
from pathlib import Path

REVISION = "564ac00e5d698512bfb532171b85d6e2c16cd9fd"
ROOT = Path(__file__).parent


def guide(name):
    base = ROOT if name == "SKILL" else ROOT / "references"
    return (base / (name + ".md")).read_text(encoding="utf-8")
