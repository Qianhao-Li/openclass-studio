"""Compile an author's named graph or hierarchy to the existing portable diagram format."""

import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class DiagramItem(BaseModel):
    model_config = ConfigDict(
        extra="forbid", populate_by_name=True, str_strip_whitespace=True
    )
    id: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=400)


class FlowNode(DiagramItem):
    group: str | None = None


class Link(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    source: str = Field(alias="from", min_length=1, max_length=80)
    to: str = Field(min_length=1, max_length=80)
    label: str = Field(default="", max_length=300)
    directed: bool = True


class Flow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nodes: list[FlowNode] = Field(min_length=1, max_length=256)
    edges: list[Link] = Field(default_factory=list, max_length=768)
    groups: list[DiagramItem] = Field(default_factory=list, max_length=128)
    direction: Literal["TB", "TD", "LR", "BT", "RL"] = "TB"


class Topic(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    label: str = Field(min_length=1, max_length=400)
    children: list["Topic"] = Field(default_factory=list, max_length=256)


def _label(text):
    # Mermaid numeric entities keep punctuation inside one quoted label.
    return re.sub(
        r'["#&<>|`\[\]{}\\%]',
        lambda m: "#" + str(ord(m[0])) + ";",
        " ".join(text.split()),
    )


def _identifier(id):
    return id.encode("utf-8").hex()


def flow_source(payload):
    flow = Flow.model_validate(payload)
    nodes = {n.id for n in flow.nodes}
    groups = {g.id for g in flow.groups}
    if len(nodes) != len(flow.nodes) or len(groups) != len(flow.groups):
        raise ValueError("Diagram identifiers must be unique")
    if any(n.group is not None and n.group not in groups for n in flow.nodes):
        raise ValueError("Unknown diagram group")
    if any(e.source not in nodes or e.to not in nodes for e in flow.edges):
        raise ValueError("A diagram edge refers to a missing node")

    def render(node):
        return f'n{_identifier(node.id)}("{_label(node.label)}")'

    lines = [
        "flowchart " + flow.direction,
        *[render(n) for n in flow.nodes if n.group is None],
    ]
    for group in flow.groups:
        lines.append(f'subgraph g{_identifier(group.id)}["{_label(group.label)}"]')
        lines.extend(render(n) for n in flow.nodes if n.group == group.id)
        lines.append("end")
    for edge in flow.edges:
        arrow = "-->" if edge.directed else "---"
        caption = '|"' + _label(edge.label) + '"|' if edge.label else ""
        lines.append(
            f"n{_identifier(edge.source)} {arrow}{caption} n{_identifier(edge.to)}"
        )
    return "\n".join(lines)


def mindmap_source(payload):
    topic = Topic.model_validate(payload)
    lines = []

    def visit(node, depth):
        if depth > 32 or len(lines) >= 512:
            raise ValueError("Mind map exceeds its node or depth budget")
        label = re.sub(r"([^\w\s])", r"\\\1", " ".join(node.label.split()))
        lines.append(("# " if depth == 0 else "  " * (depth - 1) + "- ") + label)
        for child in node.children:
            visit(child, depth + 1)

    visit(topic, 0)
    return "\n".join(lines)


def project_diagram(value, rules, fallback):
    """Project only identified nodes. Removing a node never creates a new edge or parent."""
    from .fragment_preferences import permits

    data = value.get("payload")
    if not isinstance(data, dict):
        return None, []
    allowed = lambda name: permits(rules, [name], {"chart"})
    lines = []
    if value["engine"] == "mermaid" and "nodes" in data:
        graph = Flow.model_validate(data)
        groups = [g for g in graph.groups if allowed(g.label)]
        group_ids = {g.id for g in groups}
        nodes = [
            n
            for n in graph.nodes
            if allowed(n.label) and (n.group is None or n.group in group_ids)
        ]
        ids = {n.id for n in nodes}
        labels = {n.id: n.label for n in graph.nodes}
        if not ids:
            return None, []
        lines.extend(n.label for n in graph.nodes if n.id not in ids)
        edges = []
        for edge in graph.edges:
            if edge.source in ids and edge.to in ids and allowed(edge.label):
                edges.append(edge)
            elif edge.source in labels and edge.to in labels:
                lines.append(
                    labels[edge.source]
                    + (" → " if edge.directed else " — ")
                    + labels[edge.to]
                    + (" (" + edge.label + ")" if edge.label else "")
                )
        updated = graph.model_copy(
            update={
                "nodes": nodes,
                "edges": edges,
                "groups": [g for g in groups if any(n.group == g.id for n in nodes)],
            }
        ).model_dump(by_alias=True)
    elif value["engine"] == "markmap" and "label" in data:
        root = Topic.model_validate(data)
        if not allowed(root.label):
            return None, []

        def visit(node, path):
            current = [*path, node.label]
            if any(not allowed(p) for p in current):
                lines.append(" › ".join(current))
                for child in node.children:
                    visit(child, current)
                return None
            return {
                "label": node.label,
                "children": [
                    v
                    for child in node.children
                    if (v := visit(child, current)) is not None
                ],
            }

        updated = visit(root, [])
    else:
        return None, []
    if not lines:
        return None, []
    for key in ("title", "purpose", "description"):
        if not allowed(value.get(key, "")):
            return None, [fallback] if fallback else lines
    return {**value, "payload": updated}, [fallback] if fallback else lines
