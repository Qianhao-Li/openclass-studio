"""Persistent edges from an authored chart to cells in the same saved board."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Any, Literal
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, model_validator

from openclass_core.models import BoardDocument
from openclass_core.services.rich_document import rebuild_document_from_content_json
from .components import ComponentArtifact, ComponentSpec

Node = dict[str, Any]
Identity = Annotated[str, Field(min_length=1, max_length=200)]
BINDING = "tableBinding"


class BoundPoint(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    label: Identity
    value: Identity


class TableSeries(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: Literal[1] = 1
    table: Identity
    field: Identity
    orientation: Literal["rows", "columns"]
    points: list[BoundPoint] = Field(min_length=2, max_length=100)
    unit: str = Field(max_length=80)

    @model_validator(mode="after")
    def distinct_cells(self):
        ids = [self.field, *(p.label for p in self.points), *(p.value for p in self.points)]
        if len(set(ids)) != len(ids):
            raise ValueError("A chart binding must reference distinct cells")
        return self


class RecordFields(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    array: Identity
    label: Identity
    value: Identity

    @model_validator(mode="after")
    def different_fields(self):
        if self.label == self.value:
            raise ValueError("The record label and numeric property must be distinct")
        return self


class RecordSeries(TableSeries):
    version: Literal[2] = 2
    orientation: Literal["rows"] = "rows"
    record: RecordFields


class SeriesSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: Identity
    source: TableSeries


class MultiSeries(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: Literal[3] = 3
    series: list[SeriesSource] = Field(min_length=1, max_length=32)
    snapshots: list[Identity] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def distinct_series(self):
        keys = [item.id for item in self.series] + self.snapshots
        if not 2 <= len(keys) <= 32 or len(set(keys)) != len(keys):
            raise ValueError("Each bound chart series needs a distinct identity")
        return self


def declared_tables(raw):
    if not isinstance(raw, dict):
        return set()
    values = raw.get("series")
    if raw.get("version") == 3 and isinstance(values,list):
        return {item["source"]["table"] for item in values if isinstance(item,dict)
                and isinstance(item.get("source"),dict) and isinstance(item["source"].get("table"),str)}
    return {raw["table"]} if isinstance(raw.get("table"),str) else set()


def binding_sources(rule):
    return [edge.source for edge in rule.series] if isinstance(rule, MultiSeries) else [rule]


def read_binding(raw):
    if isinstance(raw, dict) and raw.get("version") == 3:
        return MultiSeries.model_validate(raw)
    if isinstance(raw, dict) and raw.get("version") == 2:
        return RecordSeries.model_validate(raw)
    return TableSeries.model_validate(raw)


def _walk(node: Node) -> Iterator[Node]:
    yield node
    for child in node.get("content", []):
        yield from _walk(child)


def _sources(tree: Node) -> dict[str, Node]:
    found = {}
    duplicates = set()
    for node in _walk(tree):
        key = node.get("attrs", {}).get("blockId")
        if node["type"] == "table" and isinstance(key, str):
            if key in found:
                duplicates.add(key)
            found[key] = node
    return {k: v for k, v in found.items() if k not in duplicates}


def _views(tree: Node):
    return [
        n
        for n in _walk(tree)
        if n["type"] == "interactiveVisualBlock" and n.get("attrs", {}).get(BINDING)
    ]


def _read(table: Node, binding: TableSeries):
    from .table_cells import _cell, _VALUE, split_label

    if table is None:
        return None
    positions = {}
    for r, row in enumerate(table["content"]):
        for c, cell in enumerate(row.get("content", [])):
            key = cell.get("attrs", {}).get("blockId")
            if key:
                if key in positions:
                    return None
                positions[key] = (r, c, _cell(cell))
    if binding.field not in positions:
        return None
    fr, fc, field = positions[binding.field]
    if not field:
        return None
    name, header_unit = split_label(field)
    expected_unit = unicodedata.normalize("NFKC", binding.unit)
    if header_unit and unicodedata.normalize("NFKC", header_unit) != expected_unit:
        return None
    output = []
    for point in binding.points:
        if point.label not in positions or point.value not in positions:
            return None
        lr, lc, label = positions[point.label]
        vr, vc, raw = positions[point.value]
        along_rows = binding.orientation == "rows"
        if (
            not label
            or not raw
            or (along_rows and (lr != vr or fc != vc))
            or (not along_rows and (lc != vc or fr != vr))
        ):
            return None
        match = _VALUE.fullmatch(raw)
        if not match or unicodedata.normalize("NFKC", match[2] or header_unit) != expected_unit:
            return None
        exact = Decimal(match[1].replace(",", "").replace("−", "-"))
        if abs(exact) > 2**53 - 1 or Decimal(str(float(exact))) != exact:
            return None
        output.append(
            (
                vr if along_rows else vc,
                label,
                int(exact) if exact == exact.to_integral_value() else float(exact),
                point.value,
            )
        )
    output.sort()
    return name, [v[1] for v in output], [v[2] for v in output], [v[3] for v in output]


def linked_views(
    before: BoardDocument,
    after: BoardDocument,
    *,
    load: Callable,
    save: Callable,
    preserve_axis: bool = False,
    detach_invalid: bool = False,
) -> BoardDocument:
    """Update established edges only. Labels never select a chart or its source table.

    An explicit manual replacement or a deleted source freezes the chart's last
    visible values. A scoped AI request for complete propagation must resolve
    every established edge it affects, or the operation is rejected.
    """
    views = _views(before.content_json)
    if not views:
        return after
    old_tables, tables = _sources(before.content_json), _sources(after.content_json)
    old_views = {n["attrs"]["componentId"]: n["attrs"] for n in views}
    counted = Counter(n["attrs"].get("componentId") for n in views)
    tree = deepcopy(after.content_json)
    all_components = [n for n in _walk(tree) if n["type"] == "interactiveVisualBlock"]
    next_counts = Counter(n.get("attrs", {}).get("componentId") for n in all_components)
    for node in all_components:
        attrs = node.get("attrs", {})
        key = attrs.get("componentId")
        previous = old_views.get(key)
        if previous is None:
            continue
        raw = previous[BINDING]
        refs = declared_tables(raw)
        if (
            counted[key] == next_counts[key] == 1
            and attrs.get("artifactHash") == previous["artifactHash"]
            and attrs.get(BINDING) == raw
            and attrs.get("bindingStatus") == previous.get("bindingStatus")
            and refs
            and all(t in old_tables and t in tables and old_tables[t] == tables[t] for t in refs)
        ):
            # An unrelated edit leaves even a future reader's binding intact.
            continue
        try:
            binding = read_binding(raw)
        except ValueError:
            if not detach_invalid:
                raise
            attrs.pop(BINDING, None)
            attrs["bindingStatus"] = "snapshot"
            continue
        if counted[key] != 1 or next_counts[key] != 1:
            if detach_invalid:
                attrs.pop(BINDING, None)
                attrs["bindingStatus"] = "snapshot"
                continue
            raise ValueError("A linked chart has duplicate component identity")
        same_artifact = attrs.get("artifactHash") == previous["artifactHash"]
        if not same_artifact and detach_invalid:
            # Independent component edits retain their authored data as a snapshot.
            attrs.pop(BINDING, None)
            attrs["bindingStatus"] = "snapshot"
            continue
        # The previous revision owns the binding; an older editor may omit unknown attributes.
        attrs[BINDING] = binding.model_dump()
        if attrs.get("bindingStatus") == "snapshot":
            attrs.pop("bindingStatus")
        if isinstance(binding, MultiSeries):
            if binding.snapshots:
                attrs["bindingStatus"] = "partial"
            sources = {edge.source.table for edge in binding.series}
            if same_artifact and all(t in old_tables and t in tables and old_tables[t] == tables[t] for t in sources):
                continue
            from .multi_series import surviving_series, update_multi_view
            old_art = load(previous["artifactHash"])
            try:
                art = old_art if same_artifact else load(attrs["artifactHash"])
                update_multi_view(attrs, binding, old_tables, tables, old_art, art, save, preserve_axis)
            except (ValueError, KeyError, TypeError):
                if not detach_invalid:
                    raise
                remaining = surviving_series(binding, old_art, old_tables, tables)
                if remaining is None:
                    attrs.pop(BINDING, None)
                    attrs["bindingStatus"] = "snapshot"
                else:
                    update_multi_view(attrs, remaining, old_tables, tables, old_art, old_art, save, preserve_axis)
                    attrs[BINDING] = remaining.model_dump()
                    attrs["bindingStatus"] = "partial"
            else:
                if binding.snapshots:
                    attrs["bindingStatus"] = "partial"
            continue
        if (
            same_artifact and binding.table in old_tables and binding.table in tables
            and old_tables[binding.table] == tables[binding.table]
        ):
            continue
        prior = _read(old_tables.get(binding.table), binding)
        current = _read(tables.get(binding.table), binding)
        if prior is None or current is None:
            if detach_invalid:
                attrs.pop(BINDING, None)
                attrs["bindingStatus"] = "snapshot"
                continue
            raise ValueError("The linked table cells or units changed; select the source again")
        old_art = load(previous["artifactHash"])
        if isinstance(binding, RecordSeries):
            from .record_view import update_record_view

            art = old_art if same_artifact else load(attrs["artifactHash"])
            try:
                if any(len(table["content"]) != len(binding.points) + 1 for table in
                       (old_tables[binding.table], tables[binding.table])):
                    raise ValueError("The native table no longer covers exactly these records")
                update_record_view(attrs, binding, prior, current, old_art, art, save)
            except ValueError:
                if not detach_invalid:
                    raise
                attrs.pop(BINDING, None)
                attrs["bindingStatus"] = "snapshot"
            continue
        if not isinstance(old_art, ComponentArtifact) or old_art.spec.engine != "echarts":
            raise ValueError("The linked component is not a measurement chart")
        art = old_art if same_artifact else load(attrs["artifactHash"])
        if not isinstance(art, ComponentArtifact) or art.spec.engine != "echarts":
            raise ValueError("The revised component cannot display the bound series")
        option = deepcopy(art.spec.payload)
        source = old_art.spec.payload
        from .chart_semantics import update_special_chart
        try:
            special = update_special_chart(
                source, option, prior, current, binding.unit, len(tables[binding.table]["content"]) - 1
            )
        except ValueError:
            if not detach_invalid:
                raise
            attrs.pop(BINDING, None)
            attrs["bindingStatus"] = "snapshot"
            continue
        if not special:
            if (
                not isinstance(source, dict)
                or not isinstance(source.get("series"), list)
                or len(source["series"]) != 1
                or not isinstance(source["series"][0], dict)
                or not isinstance(source.get("xAxis"), dict)
                or not isinstance(source.get("yAxis"), dict)
                or source["xAxis"].get("data") != prior[1]
                or source["series"][0].get("data") != prior[2]
                or source["series"][0].get("name") != prior[0]
                or source.get("yAxis", {}).get("name") != binding.unit
            ):
                if detach_invalid:
                    attrs.pop(BINDING, None)
                    attrs["bindingStatus"] = "snapshot"
                    continue
                raise ValueError("The stored chart already differs from its bound table")
            if (
                not isinstance(option, dict)
                or not isinstance(option.get("series"), list)
                or len(option["series"]) != 1
                or not isinstance(option["series"][0], dict)
                or not isinstance(option.get("xAxis"), dict)
            ):
                raise ValueError("The bound series is missing")
            series = option["series"][0]
            if not preserve_axis:
                from .table_cells import expand_corrected_axis

                expand_corrected_axis(option, series, prior[2], current[2])
            series.update(name=current[0], data=current[2])
            option["xAxis"]["data"] = current[1]
        definition = {**art.spec.model_dump(), "payload": option}
        if art.spec.description == prior[0] + (f" ({binding.unit})" if binding.unit else ""):
            definition["description"] = current[0] + (f" ({binding.unit})" if binding.unit else "")
        if art.spec.title == prior[0]:
            definition["title"] = current[0]
            attrs["title"] = current[0]
        revised = ComponentSpec.model_validate(definition)
        if revised != art.spec:
            attrs["artifactHash"] = save(art.model_copy(update={"spec": revised, "preview_png": ""}))
    return after if tree == after.content_json else rebuild_document_from_content_json(after, tree)


def archive_table_edit(
    before: BoardDocument,
    proposed: BoardDocument,
    owner: str,
    archive,
    *,
    original_input: BoardDocument | None = None,
    strict: bool = False,
):
    """Return candidate plus new resource bytes. Only the enclosing CAS publishes either."""
    from .assets import artifact_bytes, parse_artifact
    from openclass_core.services.ridoc_v3 import RidocV3Error

    if before.content_json == proposed.content_json:
        return proposed, {}
    if original_input is not None and original_input.content_json != before.content_json:
        # A repeated autosave still carries the original chart and calculated cells.
        # Replay against its own transaction input and compare the complete resulting tree.
        replay, _ = archive_table_edit(original_input, proposed, owner, archive)
        if (replay.id, replay.title, replay.page_settings, replay.content_json) == (
            before.id,
            before.title,
            before.page_settings,
            before.content_json,
        ):
            return before, {}
    from openclass_core.services.existing_board.data_dependencies import reconcile_dependencies

    proposed = reconcile_dependencies(before, proposed, load=lambda digest: parse_artifact(archive.assets[digest], digest))
    resources = {}

    def store(artifact):
        raw = artifact_bytes(artifact)
        digest = sha256(raw).hexdigest()
        resources[digest] = raw
        return digest

    if original_input is not None and _views(before.content_json):
        # An autosave retry can still carry the chart hash sent before this same
        # transaction derived a new one. Use the two saved states as evidence.
        initial = {n["attrs"]["componentId"]: n["attrs"] for n in _views(original_input.content_json)}
        current = {n["attrs"]["componentId"]: n["attrs"] for n in _views(before.content_json)}
        tree = deepcopy(proposed.content_json)
        for node in _views(tree):
            attrs = node["attrs"]
            key = attrs["componentId"]
            if (
                key in initial
                and key in current
                and attrs["artifactHash"] == initial[key]["artifactHash"]
                and attrs.get(BINDING) == initial[key].get(BINDING) == current[key].get(BINDING)
            ):
                attrs["artifactHash"] = current[key]["artifactHash"]
        if tree != proposed.content_json:
            proposed = rebuild_document_from_content_json(proposed, tree)
    try:
        candidate = linked_views(
            before,
            proposed,
            load=lambda digest: parse_artifact(archive.assets[digest], digest),
            save=store,
            detach_invalid=not strict,
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise RidocV3Error("The bound chart could not be verified against the saved table") from exc
    return candidate, resources


def visual_resource_refs(archive, *documents):
    from .assets import document_artifact_hashes, parse_artifact

    roots = {digest for doc in documents for digest in document_artifact_hashes(doc)}
    refs = set(roots)
    for digest in roots:
        art = parse_artifact(archive.assets[digest], digest)
        if isinstance(art, ComponentArtifact):
            refs.update(art.resource_hashes())
    return refs
