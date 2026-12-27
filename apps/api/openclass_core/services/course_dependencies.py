"""Derive advisory review flags from the currently visible, versioned premises."""
from collections import defaultdict, deque

from .course_context_refs import resolve_reference, saved_references
from .ridoc_v3 import RidocMessageNode


def overlaps(a, b):
    if "exchange" in (a.part, b.part):
        return True
    return a.part == b.part and (a.part == "document" or max(a.start, b.start) < min(a.end, b.end))


def review_impacts(nodes, current_document):
    # Only an explicit "uses" edge propagates. A quotation or retrieved match proves no reliance.
    edges = defaultdict(list)
    replacements = defaultdict(list)
    pending = deque()
    affected = {}
    for identity, node in nodes.items():
        if not isinstance(node, RidocMessageNode):
            continue
        for ref in saved_references(node):
            if ref.relation not in ("uses", "replaces"):
                continue
            target = nodes.get(ref.node_id)
            if ref.relation == "replaces":
                if resolve_reference(ref, target) is not None:
                    replacements[ref.node_id].append((ref, identity))
                continue
            if target is None:
                pending.append((identity, "outside_or_missing", ref.node_id, None))
            elif resolve_reference(ref, target) is None:
                pending.append((identity, "changed", ref.node_id, None))
            elif ref.part == "document" and ref.digest != current_document:
                pending.append((identity, "earlier_document", ref.node_id, None))
            else:
                edges[ref.node_id].append((identity, ref))
    for key, changes in replacements.items():
        for identity, premise in edges[key]:
            change = next((by for ref, by in reversed(changes) if overlaps(ref, premise)), None)
            if change and change != identity:
                pending.append((identity, "replaced", key, change))
    while pending:
        key, reason, via, change = pending.popleft()
        if key in affected:
            continue
        affected[key] = {"reason": reason, "via": via}
        if change:
            affected[key]["correction"] = change
        for child, _ in edges[key]:
            pending.append((child, "upstream", key, change))
    return affected
