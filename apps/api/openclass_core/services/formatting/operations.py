"""Apply an atomic plan to a copy of the original rich tree, without parsing its Markdown."""

from copy import deepcopy

from openclass_core.models import DocumentPageSettings
from openclass_core.format_models import FormatPlan
from .properties import FLOW, MARKS, PAGE, PARA, TEXT, parsed
from .templates import capture, selector, validate_template


def children(node):
    return node.get("content") or []


def visible(node):
    if node.get("type") == "text":
        return node["text"]
    if node.get("type") == "hardBreak":
        return "\n"
    if not children(node):
        return "\ufffc"
    return "".join(visible(c) for c in children(node))


def change_mark(node, key, value):
    marks = list(node.get("marks", []))
    if key == "clearFormatting":
        marks = [
            m for m in marks if m["type"] not in {*MARKS, "highlight", "textStyle"}
        ]
    elif key in MARKS or key == "highlight":
        opposite = {"superscript": "subscript", "subscript": "superscript"}.get(key)
        marks = [
            m
            for m in marks
            if m["type"] != key and not (value and m["type"] == opposite)
        ]
        if value:
            marks.append(
                {
                    "type": key,
                    **({"attrs": {"color": value}} if key == "highlight" else {}),
                }
            )
    else:
        style = next((m for m in marks if m["type"] == "textStyle"), {})
        attrs = dict(style.get("attrs") or {})
        if value is not None:
            attrs[key] = value
        else:
            attrs.pop(key, None)
        marks = [m for m in marks if m["type"] != "textStyle"]
        if any(v is not None for v in attrs.values()):
            marks.append({"type": "textStyle", "attrs": attrs})
    if marks == node.get("marks") or sorted(marks, key=lambda m: m["type"]) == sorted(
        node.get("marks", []), key=lambda m: m["type"]
    ):
        return
    if marks:
        node["marks"] = marks
    else:
        node.pop("marks", None)


def mark_range(node, key, value, lo, hi):
    if node["type"] in (
        "codeBlock",
        "blockMath",
        "inlineMath",
        "interactiveVisualBlock",
    ):
        return False
    offset, out, touched = 0, [], False
    for child in children(node):
        length = len(visible(child))
        a, b = max(0, lo - offset), min(length, hi - offset)
        offset += length
        if (
            a < b
            and child["type"] == "text"
            and not any(m["type"] == "code" for m in child.get("marks", []))
        ):
            t = child["text"]
            middle = deepcopy(child)
            middle["text"] = t[a:b]
            change_mark(middle, key, value)
            if middle.get("marks") == child.get("marks"):
                out.append(child)
                touched = True
                continue
            if a:
                out.append({**child, "text": t[:a]})
            out.append(middle)
            if b < length:
                out.append({**child, "text": t[b:]})
            touched = True
        else:
            if a < b and children(child):
                touched |= mark_range(child, key, value, a, b)
            out.append(child)
    if touched:
        node["content"] = out
    return touched


def matches(node, target):
    typ = node["type"]
    return (
        target in ("all", typ, selector(node))
        or target == "list"
        and typ in ("orderedList", "bulletList")
    )


def descendants(node, key, target, inside=False):
    inside |= matches(node, target)
    typ = node["type"]
    if inside and (
        key in TEXT
        and typ in ("heading", "paragraph", "citationReference")
        or key in PARA
        and typ in ("heading", "paragraph")
        or key in ("headingLevel", "guardLines")
        and typ in ("heading", "paragraph")
        or key in ("width", "wrap", "textAlign")
        and typ == "image"
        or key in ("cellFill", "columnWidth")
        and typ in ("tableCell", "tableHeader")
    ):
        yield node
        return
    for c in children(node):
        yield from descendants(c, key, target, inside)


def set_attr(node, key, value):
    attrs = dict(node.get("attrs") or {})
    if value is None:
        attrs.pop(key, None)
    else:
        attrs[key] = value
    if attrs or "attrs" in node:
        node["attrs"] = attrs


def change_kind(blocks, indexes, value):
    """Only convert compatible whole paragraphs, keeping their identity and child marks."""
    groups = []
    for i in indexes:
        if not groups or groups[-1][-1] + 1 != i:
            groups.append([])
        groups[-1].append(i)
    for group in reversed(groups):
        replaced = []
        for i in group:
            block = blocks[i]
            if block["type"] == "paragraph":
                replaced.append(block)
            elif block["type"] in ("orderedList", "bulletList", "blockquote"):
                if (block.get("attrs") or {}).get("liveContents"):
                    raise ValueError("Generated contents must be edited in the outline")
                for item in children(block):
                    replaced.extend(
                        children(item) if item["type"] == "listItem" else [item]
                    )
            else:
                raise ValueError("Select only paragraphs or lists")
        if any(n["type"] != "paragraph" for n in replaced):
            raise ValueError("A nested list needs a more specific target")
        if value != "paragraph":
            items = (
                replaced
                if value == "blockquote"
                else [{"type": "listItem", "content": [p]} for p in replaced]
            )
            replaced = [{"type": value, "content": items}]
        blocks[group[0] : group[-1] + 1] = replaced


def number_headings(blocks, enabled):
    stack = []
    for node in blocks:
        if node["type"] != "heading" or (node.get("attrs") or {}).get("tocTitle"):
            continue
        level = (node.get("attrs") or {}).get("level", 1)
        count = 1
        while stack and stack[-1][0] >= level:
            old, n = stack.pop()
            if old == level:
                count = n + 1
        stack.append((level, count))
        set_attr(
            node,
            "outlineNumber",
            ".".join(str(n) for _, n in stack) if enabled else None,
        )


def apply_plan(document, plan: FormatPlan, *, allowed=None, exact=None):
    from openclass_core.services.rich_document.core import (
        rebuild_document_from_content_json,
    )

    doc = document.model_copy(deep=True)
    blocks = doc.content_json.get("content") or []
    settings = doc.page_settings
    if not blocks or len(blocks) > 100000:
        raise ValueError("Invalid document size")
    if allowed is not None and (
        not allowed or not set(allowed) <= set(range(len(blocks)))
    ):
        raise ValueError("Unverified target")
    budget = 256

    def apply(step, optional=False):
        nonlocal settings, budget
        budget -= 1
        if budget < 0:
            raise ValueError("Too many style changes")
        key = step.property
        value = parsed(key, step.value)
        cell_scope = step.row is not None or step.column is not None
        if cell_scope and (
            key not in (*TEXT, *PARA, "cellFill", "columnWidth")
            or step.target not in ("all", "table", "tableCell", "tableHeader")
        ):
            raise ValueError("A row or column selector requires a table style")
        global_action = key in PAGE or key in {
            "saveTemplate",
            "applyTemplate",
            "deleteTemplate",
            "numberHeadings",
        }
        if global_action and (
            allowed is not None
            or step.start is not None
            or step.end is not None
            or step.text
            or step.target != "all"
        ):
            raise ValueError("Global formatting requires a whole-document request")
        if key in PAGE:
            settings = DocumentPageSettings.model_validate(
                {
                    **settings.model_dump(),
                    key: getattr(DocumentPageSettings(), key)
                    if value is None
                    else value,
                }
            )
            doc.page_settings = settings
            return
        if key == "numberHeadings":
            number_headings(blocks, value)
            return
        if key in ("saveTemplate", "applyTemplate", "deleteTemplate"):
            templates = {t.name: t for t in settings.style_templates}
            if key == "saveTemplate":
                templates[value] = capture(doc, value)
            elif value not in templates:
                raise ValueError("Unknown style template")
            elif key == "deleteTemplate":
                del templates[value]
            else:
                for command in validate_template(templates[value]).steps:
                    apply(command, True)
                return
            settings = DocumentPageSettings.model_validate(
                {**settings.model_dump(), "style_templates": list(templates.values())}
            )
            doc.page_settings = settings
            return
        scope = sorted(allowed) if allowed is not None else list(range(len(blocks)))
        if step.start is not None or step.end is not None:
            start = step.start
            end = step.end if step.end is not None else start
            if (
                start is None
                or end < start
                or end >= len(blocks)
                or not set(range(start, end + 1)).issubset(scope)
            ):
                raise ValueError("Out-of-scope block")
            scope = list(range(start, end + 1))
        if key == "copyFormat":
            if value not in (allowed if allowed is not None else range(len(blocks))):
                raise ValueError("Format source outside target")
            ref = deepcopy(blocks[value])
            if ref["type"] not in ("paragraph", "heading"):
                raise ValueError("Select a styled heading or paragraph")
            mode = step.model_copy(
                update={"property": "clearFormatting", "value": "true"}
            )
            apply(mode)
            for k in PARA:
                raw = (ref.get("attrs") or {}).get(k)
                if raw is not None:
                    apply(step.model_copy(update={"property": k, "value": str(raw)}))
            for mark in next(
                (c.get("marks", []) for c in children(ref) if c.get("type") == "text"),
                [],
            ):
                typ = mark["type"]
                for k, v in (
                    (mark.get("attrs") or {}).items()
                    if typ == "textStyle"
                    else [(typ, (mark.get("attrs") or {}).get("color", "true"))]
                ):
                    if k in TEXT and v is not None:
                        apply(step.model_copy(update={"property": k, "value": str(v)}))
            return
        if key == "repairLayout":
            from .layout import repair, inspect_layout

            if step.target != "all" or step.text:
                raise ValueError("Use a verified block range for layout repair")
            repair(doc, scope, inspect_layout(doc, measure=allowed is None))
            return
        if key == "listType":
            if step.text or exact or len(plan.steps) > 1 and step is not plan.steps[-1]:
                raise ValueError(
                    "List restructuring requires whole blocks and must run last"
                )
            chosen = [i for i in scope if matches(blocks[i], step.target)]
            if not chosen:
                raise ValueError("No list target")
            change_kind(blocks, chosen, value)
            return
        hit = 0
        for i in scope:
            block = blocks[i]
            if key in FLOW and key != "guardLines":
                if key == "sectionColumns" and allowed is not None:
                    # A local format must not change the next untouched section.
                    raise ValueError(
                        "Starting a continuous section needs document scope"
                    )
                if matches(block, step.target):
                    if step.text:
                        raise ValueError("Sections require block targets")
                    set_attr(block, key, value)
                    hit += 1
                continue
            if cell_scope:
                if block["type"] != "table":
                    continue
                items = (
                    item
                    for r, row in enumerate(children(block))
                    if step.row in (None, r)
                    for c, cell in enumerate(children(row))
                    if step.column in (None, c)
                    for item in descendants(
                        cell, key, "all" if step.target == "table" else step.target
                    )
                )
            else:
                items = descendants(block, key, step.target)
            for item in items:
                if key in TEXT:
                    raw = visible(item)
                    lo, hi = 0, len(raw)
                    if exact:
                        if item is not block:
                            raise ValueError("Select a text paragraph")
                        lo, hi = exact[i]
                    if step.text:
                        part = raw[lo:hi]
                        if step.text not in part:
                            continue
                        if part.count(step.text) != 1:
                            raise ValueError("Multiple matching phrases")
                        lo += part.index(step.text)
                        hi = lo + len(step.text)
                    if not mark_range(item, key, value, lo, hi):
                        continue
                elif step.text:
                    raise ValueError("Character ranges apply only to text marks")
                elif key == "headingLevel":
                    item["type"] = "heading" if value else "paragraph"
                    set_attr(item, "level", value or None)
                    if not value:
                        set_attr(item, "outlineNumber", None)
                elif key == "columnWidth":
                    count = (item.get("attrs") or {}).get("colspan") or 1
                    if not isinstance(count, int) or not 1 <= count <= 256:
                        raise ValueError("Invalid cell span")
                    set_attr(item, "colwidth", [value] * count if value else None)
                else:
                    set_attr(item, key, value)
                    if key == "width":
                        set_attr(item, "height", None)
                hit += 1
        if step.text and hit != 1 or not hit and not optional:
            raise ValueError("Missing or ambiguous target")

    for step in plan.steps:
        apply(step)
    if doc.content_json == document.content_json:
        return doc
    return rebuild_document_from_content_json(doc, doc.content_json)
