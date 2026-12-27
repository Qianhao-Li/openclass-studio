"""Templates carry appearance only. Never copy content, source URLs or running text."""

from openclass_core.format_models import FormatStep, StyleTemplate
from .properties import MARKS, PAGE, PARA, TEXT, parsed


def selector(node):
    kind = node.get("type")
    if kind == "paragraph":
        return "body"
    if kind == "heading":
        return "h" + str((node.get("attrs") or {}).get("level", 1))
    return kind


SAFE_PAGE = {k for k, v in PAGE.items() if v != "text"}
SAFE_KEYS = (
    SAFE_PAGE
    | set(PARA)
    | (set(TEXT) - {"clearFormatting"})
    | {"cellFill", "guardLines", "wrap"}
)


def validate_template(template):
    for step in template.steps:
        if (
            step.start is not None
            or step.end is not None
            or step.text
            or step.row is not None
            or step.column is not None
            or step.property not in SAFE_KEYS
            or step.property in SAFE_PAGE
            and step.target != "all"
        ):
            raise ValueError("Templates can contain reusable styles only")
        parsed(step.property, step.value)
    return template


def capture(document, name):
    steps = []

    def add(target, key, value):
        if value is None:
            return
        v = str(value).lower() if isinstance(value, bool) else str(value)
        try:
            parsed(key, v)
        except (TypeError, ValueError):
            return
        steps.append(FormatStep(target=target, property=key, value=v))

    for key in sorted(SAFE_PAGE):
        add("all", key, getattr(document.page_settings, key))
    seen = set()
    for node in document.content_json.get("content", []):
        kind = selector(node)
        if kind in seen or kind not in ("body", "h1", "h2", "h3", "h4", "h5", "h6"):
            continue
        first = next(
            (c for c in node.get("content", []) if c.get("type") == "text"), None
        )
        if not first:
            continue
        seen.add(kind)
        for key in [*PARA, "guardLines"]:
            add(kind, key, (node.get("attrs") or {}).get(key))
        for mark in first.get("marks", []):
            attrs = mark.get("attrs") or {}
            typ = mark.get("type")
            if typ in MARKS:
                add(kind, typ, True)
            if typ == "highlight":
                add(kind, typ, attrs.get("color"))
            if typ == "textStyle":
                for key in ("fontFamily", "fontSize", "color"):
                    add(kind, key, attrs.get(key))
    return StyleTemplate(name=name, steps=steps)
