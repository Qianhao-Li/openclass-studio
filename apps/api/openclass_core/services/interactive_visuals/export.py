"""Embed only the current board's verified visual assets in an HTML export."""

from __future__ import annotations

import html
import re

from openclass_core.models import BoardDocument
from openclass_core.services.ridoc_v3 import RidocArchiveV3
from .assets import document_artifact_hashes
from .read_service import visual_view

_VISUAL = re.compile(
    r'<section\b(?=[^>]*\bdata-type="interactive-visual-block")(?P<attrs>[^>]*)>.*?</section\s*>',
    re.IGNORECASE | re.DOTALL,
)
_MAX_EXPORT_BYTES = 64 * 1024 * 1024


def embed_visuals(content: str, document: BoardDocument, archive: RidocArchiveV3) -> str:
    roots = document_artifact_hashes(document)
    size = 0

    def embed(match: re.Match) -> str:
        nonlocal size
        digest = re.search(r'data-artifact-hash="([0-9a-f]{64})"', match["attrs"])
        if digest is None or digest[1] not in roots:
            return match[0]
        view = visual_view(archive, digest[1])
        title = html.escape(view["title"], quote=True)
        caption = html.escape(view["description"])
        source = html.escape(view["srcdoc"], quote=True)
        preview = (
            '<img class="openclass-visual-print" alt="' + title
            + '" src="data:image/png;base64,' + view["preview_png"] + '">'
            if view["preview_png"] else ""
        )
        figure = (
            '<figure class="openclass-visual"><h3>' + title + '</h3>'
            '<iframe title="' + title + '" sandbox="allow-scripts" referrerpolicy="no-referrer"'
            ' style="width:100%;height:600px;border:0" srcdoc="' + source + '"></iframe>'
            + preview + '<figcaption>' + caption + '</figcaption></figure>'
        )
        size += len(figure.encode("utf-8"))
        if size > _MAX_EXPORT_BYTES:
            from openclass_core.services.html_document_export import HtmlExportBudgetError

            raise HtmlExportBudgetError("Interactive HTML export exceeds 64 MiB.")
        return figure

    return _VISUAL.sub(embed, content)
