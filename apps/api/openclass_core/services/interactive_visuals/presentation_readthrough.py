"""Project the assembled, authorized teaching sequence for the final reader review."""

from collections import Counter
from dataclasses import dataclass

from openclass_core.services.board_browser_review import BoardBrowserUnavailable, inspect_board


@dataclass
class BoardReadthrough:
    sequence: list[dict]
    layout: dict

    def for_batch(self, anchors):
        # Long writes share the order of sections; detailed readings stay beside their source.
        groups = []
        nearby = []
        for row in self.sequence:
            if not groups or groups[-1]["section"] != row["section"]:
                groups.append({"section": row["section"], "first_anchor": row["anchor"], "kinds": Counter()})
            groups[-1]["kinds"][row["kind"]] += 1
            if row["anchor"] in anchors:
                nearby.append(row)
        return {"sections": groups, "reading_order": nearby, "layout": self.layout}


def assemble(document, context, proposals, omitted, linked_tables=None):
    """Keep source anchors stable while insertions, accepted moves and replacements change order."""
    by_position = {}
    for plan, figure, record in proposals.values():
        by_position.setdefault((plan.anchor, plan.position), []).append((figure, record))
    authorized = {r["anchor"]: r for r in context.blocks}
    contents, scoped_nodes, sequence = [], [], []
    bound = linked_tables or {}

    def append(node, anchor, row):
        contents.append(node)
        if anchor in authorized:
            scoped_nodes.append(node)
            sequence.append({"anchor": anchor, "section": context.section_by_anchor[anchor], **row})

    for anchor, node in enumerate(document.content_json.get("content", []), 1):
        for position in ("before", "original", "after"):
            if position == "original":
                if anchor in omitted:
                    continue
                label = authorized.get(anchor, {}).get("text") or ""
                append(bound.get(anchor, node), anchor, {"kind": node["type"], "label": label[:130]})
                continue
            for figure, record in by_position.get((anchor, position), []):
                append(figure, anchor, {"kind": figure["type"], "label": record["observation"],
                                       "component_id": record["component_id"], "position": position})
    return contents, scoped_nodes, sequence


def readthrough(document, context, proposals, omitted):
    _, nodes, sequence = assemble(document, context, proposals, omitted)
    scoped = document.model_copy(update={"content_json": {"type": "doc", "content": nodes}})
    try:
        report = inspect_board(scoped, responsive=True)
    except BoardBrowserUnavailable:
        return BoardReadthrough(sequence, {"status": "unavailable"})
    layouts = []
    for view in report["viewports"]:
        issues = []
        for issue in view["issues"]:
            index = issue["block"]
            if 0 <= index < len(sequence):
                issues.append({**sequence[index], "problem": issue["kind"]})
        layouts.append({"width": view["width"], "issues": issues})
    for formula in report["math"]:
        if formula.get("error"):
            sequence[formula["block"]]["formula_error"] = formula["error"][:140]
    return BoardReadthrough(sequence, {"status": "measured", "viewports": layouts})
