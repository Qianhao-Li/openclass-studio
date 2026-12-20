from openclass_core.models import BoardDocument
from openclass_core.services.board_formula_review import apply_spans, certain_spans, walk
from openclass_core.services.rich_document.core import _EXPLICIT_RATIO_RE, _raw_latex_fragments, tiptap_doc_to_html


def restore_standalone_roman_math(document: BoardDocument) -> BoardDocument:
    """Project complete TeX paragraphs flattened by the old roman math check."""
    nodes = document.content_json.get("content")
    if not isinstance(nodes, list):
        return document
    restored = nodes.copy()
    changed = False
    for index, node in enumerate(nodes):
        if not isinstance(node, dict) or node.get("type") != "paragraph":
            continue
        children = node.get("content") or []
        if any(not isinstance(child, dict) or child.get("type") != "text" or child.get("marks") for child in children):
            continue
        source = "".join(child.get("text", "") for child in children).strip()
        if r"\mathrm" not in source:
            continue
        fragments = _raw_latex_fragments(source)
        if len(fragments) == 1 and fragments[0][:2] == (0, len(source)):
            restored[index] = {"type": "blockMath", "attrs": {**(node.get("attrs") or {}), "latex": fragments[0][2]}}
            changed = True
    if not changed:
        return document
    tree = {**document.content_json, "content": restored}
    return document.model_copy(update={"content_json": tree, "content_html": tiptap_doc_to_html(tree)})


def restore_board_math(document: BoardDocument) -> BoardDocument:
    """Restore complete formulas in the view of a previously saved board."""
    document = restore_standalone_roman_math(document)
    repairs = {}
    # A Chinese word can touch each dollar delimiter in an older text node.
    for path, node in walk(document.content_json):
        text = node.get("text") or ""
        if node.get("type") != "text" or ":" not in text or ("$" not in text and "\\" not in text):
            continue
        ratios = tuple(
            span for span in certain_spans(text, standalone=False)
            if _EXPLICIT_RATIO_RE.fullmatch(span.latex)
        )
        if ratios:
            repairs[path] = ratios
    if not repairs:
        return document
    projected = apply_spans(document, repairs)
    return document.model_copy(update={
        "content_json": projected.content_json,
        "content_html": projected.content_html,
    })
