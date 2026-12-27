"""Provide portable math rendering for exported board documents."""

from __future__ import annotations
import base64
import re
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def formula_resources() -> tuple[str, str]:
    directory = Path(__file__).resolve().parents[5] / "node_modules" / "katex" / "dist"
    css_path = directory / "katex.min.css"
    scripts = [directory / name for name in ("katex.min.js", "contrib/mhchem.min.js")]
    if not css_path.is_file() or any(not path.is_file() for path in scripts):
        return "", ""
    css = css_path.read_text()

    def font(match):
        relative = match[1].strip("'\"")
        path = (directory / relative).resolve()
        if directory.resolve() not in path.parents or not path.is_file():
            raise ValueError("Offline formula font is unavailable")
        mime = (
            "font/woff2"
            if path.suffix == ".woff2"
            else "font/woff"
            if path.suffix == ".woff"
            else "font/ttf"
        )
        return (
            "url(data:"
            + mime
            + ";base64,"
            + base64.b64encode(path.read_bytes()).decode()
            + ")"
        )

    css = re.sub(r"url\(([^)]+)\)", font, css)
    script_tags = []
    for path in scripts:
        source = path.read_text().replace("</script", "<\\/script")
        script_tags.append("<script>" + source + "</script>")
    notice = (directory.parent / "LICENSE").read_text(encoding="utf-8").replace("--", "—")
    return "<!--\n" + notice + "\n--><style>" + css + "</style>", "".join(script_tags)
