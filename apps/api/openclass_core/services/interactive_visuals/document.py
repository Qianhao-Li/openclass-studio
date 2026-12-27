"""Rich-document projections for a content-addressed Board component."""

from __future__ import annotations

import html

from .assets import HASH


def node_markdown(attrs):
    title = str(attrs.get("title") or "Interactive visualization").replace("\n", " ")
    return f"Interactive visualization: {title}"


def node_html(attrs):
    digest = str(attrs.get("artifactHash", ""))
    if not HASH.fullmatch(digest):
        raise ValueError("Invalid interactive block resource")
    title = html.escape(str(attrs.get("title") or "Interactive visualization"))
    component = html.escape(str(attrs.get("componentId") or ""), quote=True)
    height = max(280, min(1000, int(attrs.get("height") or 560)))
    return (f'<section data-type="interactive-visual-block" data-artifact-hash="{digest}" '
            f'data-component-id="{component}" data-height="{height}" data-title="{title}">'
            f'<p>{title}</p><p>Interactive visualization</p></section>')


def parse_node_attrs(attrs):
    digest = attrs.get("data-artifact-hash", "")
    if not HASH.fullmatch(digest): raise ValueError("Invalid interactive resource")
    return {"artifactHash": digest, "componentId": attrs.get("data-component-id", ""),
            "title": attrs.get("data-title", "Interactive visualization"),
            "height": max(280, min(1000, int(attrs.get("data-height", "560"))))}
