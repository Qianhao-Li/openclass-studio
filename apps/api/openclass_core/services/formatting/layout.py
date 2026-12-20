"""Section boundaries live on existing top-level nodes. Never split a table or a formula."""

from __future__ import annotations
from openclass_core.services.formatting.operations import children, set_attr, visible


def sections(document):
    count = document.page_settings.columns
    for node in children(document.content_json):
        attrs = node.get("attrs") or {}
        if attrs.get("sectionColumns") in (1, 2):
            count = int(attrs["sectionColumns"])
        yield (1 if attrs.get("spanColumns") is True else count), node


def gap(settings):
    return settings.column_gap_mm if settings.column_gap_mm is not None else 12.7


def printable_width(settings, count):
    size = {"a4": (210, 297), "a3": (297, 420), "letter": (215.9, 279.4)}[
        settings.page_size
    ]
    paper = size[int(settings.orientation == "landscape")]
    margin = {"normal": 25.4, "narrow": 12.7, "wide": 31.8}[settings.margin_preset]
    return int((paper - 2 * margin - (count - 1) * gap(settings)) * 96 / 25.4 / count)


def inspect_layout(doc, *, measure=False):
    issues = []
    rows = list(sections(doc))
    for i, (count, node) in enumerate(rows):
        attrs = node.get("attrs") or {}
        typ = node.get("type")
        available = printable_width(doc.page_settings, count)

        def report(code, **fix):
            issues.append({"index": i, "code": code, "fix": fix})

        if typ == "heading" and i + 1 < len(rows) and attrs.get("keepNext") is None:
            report("heading", keepNext=True)
        if (
            typ == "paragraph"
            and attrs.get("guardLines") is None
            and len(visible(node)) > 70
        ):
            report("widows", guardLines=True)
        if (
            typ == "image"
            and isinstance(attrs.get("width"), (int, float))
            and attrs["width"] > available
        ):
            if count == 2:
                fix = {"spanColumns": True}
                full = printable_width(doc.page_settings, 1)
                if attrs["width"] > full:
                    fix.update(width=full, height=None)
                report("image", **fix)
            else:
                report("image", width=available, height=None)
        if typ == "table":
            widths = [
                (cell.get("attrs") or {}).get("colwidth")
                for cell in children((children(node) or [{}])[0])
            ]
            width = sum(
                sum(x for x in w if type(x) in (int, float))
                if isinstance(w, list)
                else 68
                for w in widths
            )
            if width > available:
                if count == 2:
                    report("table", spanColumns=True)
                else:
                    report("table", fitTable=available)
        if typ == "pageBreak" and (
            i == 0 or i == len(rows) - 1 or rows[i - 1][1].get("type") == "pageBreak"
        ):
            report("pageBreak")
        if attrs.get("breakBefore") == "column" and count == 1:
            report("break", breakBefore=None)
    if measure:
        from openclass_core.services.board_browser_review import (
            inspect_board,
            BoardBrowserUnavailable,
        )

        try:
            review = inspect_board(doc)
        except BoardBrowserUnavailable:
            issues.append({"index": -1, "code": "unavailable", "fix": {}})
        else:
            for issue in review.get("issues", []):
                i = issue["block"]
                if not 0 <= i < len(rows):
                    continue
                count, node = rows[i]
                code = (
                    "formula"
                    if "Math" in str(node.get("type"))
                    or any("Math" in str(c.get("type")) for c in children(node))
                    else "overlap"
                )
                issues.append(
                    {
                        "index": i,
                        "code": code,
                        "fix": {"spanColumns": True} if count == 2 else {},
                    }
                )
    return issues


def repair(document, scope, issues=None):
    if issues is None:
        issues = inspect_layout(document)
    limited = set(scope)
    for issue in issues:
        if issue["index"] in limited:
            node = document.content_json["content"][issue["index"]]
            for key, value in issue["fix"].items():
                if key == "fitTable":
                    count = max(
                        (
                            sum(
                                int((c.get("attrs") or {}).get("colspan") or 1)
                                for c in children(r)
                            )
                            for r in children(node)
                        ),
                        default=0,
                    )
                    if count and value // count >= 25:
                        for row in children(node):
                            for cell in children(row):
                                span = int(
                                    (cell.get("attrs") or {}).get("colspan") or 1
                                )
                                if 1 <= span <= 256:
                                    set_attr(cell, "colwidth", [value // count] * span)
                else:
                    set_attr(node, key, value)


def html_flow(document, render):
    """Use actual grouped sections for the print/export engine, including one wide exhibit."""
    from itertools import groupby

    out = []
    for count, group in groupby(sections(document), key=lambda pair: pair[0]):
        out.append(
            f'<section data-flow="{count}" style="column-count:{count};column-gap:{gap(document.page_settings)}mm">'
        )
        for _, node in group:
            attrs = node.get("attrs") or {}
            style = ""
            if attrs.get("guardLines"):
                style += "orphans:2;widows:2;"
            if attrs.get("breakBefore") in ("column", "page"):
                style += "break-before:" + attrs["breakBefore"] + ";"
            body = render(node)
            out.append(f'<div style="{style}">{body}</div>' if style else body)
        out.append("</section>")
    return "".join(out)


def has_flow(document):
    return any(
        any(
            (n.get("attrs") or {}).get(key)
            for key in ("sectionColumns", "spanColumns", "breakBefore", "guardLines")
        )
        for n in children(document.content_json)
    )


def contains_styles(node):
    from .properties import PARA, FLOW

    if not isinstance(node, dict):
        return False
    attrs = node.get("attrs") or {}
    if isinstance(attrs, dict) and any(
        attrs.get(k) is not None
        for k in (*PARA, *FLOW, "cellFill", "wrap", "outlineNumber", "width")
    ):
        return True
    if any(
        isinstance(m, dict)
        and m.get("type")
        in ("textStyle", "highlight", "underline", "strike", "superscript", "subscript")
        for m in node.get("marks") or []
    ):
        return True
    return any(contains_styles(n) for n in children(node))
