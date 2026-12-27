"""Generate final board fragments from originals, then assemble without another AI.

The only intermediate model product is a structural control plan. Previously
generated text is never put back into a source context or sent to another writer.
"""
from __future__ import annotations
import base64
from dataclasses import dataclass, field, replace
from pydantic import ValidationError
import hashlib
from itertools import chain
import json
from openclass_core.models import new_id
from openclass_core.services.ai_execution_adapter import BoardGenerationExecutionRequest, StructuredBoardGenerationResult
from openclass_core.services.codex_app_server import CodexTurnCancelledError
from openclass_core.services.original_generation_plan import GenerationPart, OriginalInputCapacity, OriginalInputCapacityError, OriginalSourceDependencyError, is_capacity_failure, plan_original_batch, resolve_original_parts

@dataclass
class OriginalBoardResult:
    turn: StructuredBoardGenerationResult
    content: str
    input_parts: list[dict] = field(default_factory=list)
    omitted_visual_ids: list[str] = field(default_factory=list)
    missing_sections: list[str] = field(default_factory=list)

class OriginalFragmentUnavailable(RuntimeError):
    pass


def _cancelled(callback):
    if callback is not None and callback():
        raise CodexTurnCancelledError('Original-source board generation was cancelled')

def _image_digest(image):
    return hashlib.sha256(base64.b64decode(image.partition(',')[2], validate=True)).hexdigest()

def _unit_ids(batch):
    return [item.id for item in batch.evidence_items]

def _add_optional_pdf_context(batch, part, visuals, provider, capacity):
    from openclass_core.services.original_source_delivery import combine_original_batches

    context_batches = getattr(provider, "context_batches", {})
    if not context_batches:
        return batch, part, visuals
    groups = {}
    for visual in visuals:
        identity = visual.metadata.get("visual_group_id") or visual.visual_id
        groups.setdefault(identity, []).append(visual)
    accepted, added = [], []

    def try_add(dependencies):
        nonlocal batch
        needed = [identity for identity in context_batches if identity in dependencies and identity not in _unit_ids(batch)]
        if not needed:
            return True
        candidate = combine_original_batches([batch, *(context_batches[identity] for identity in needed)])
        if capacity is not None and not capacity.fits(candidate):
            return False
        batch = candidate
        added.extend(needed)
        return True

    for items in groups.values():
        dependencies = {identity for item in items for identity in item.metadata.get("dependency_unit_ids", [])}
        if try_add(dependencies):
            accepted.extend(items)
    if hasattr(provider, "context_for_units"):
        dependencies = provider.context_for_units(part.unit_ids)
        for identity in context_batches:
            if identity in dependencies:
                try_add({identity})
    return batch, replace(part, context_ids=list(dict.fromkeys([*part.context_ids, *added]))), accepted


def _request_for_batch(*, requirement, teaching_plan, content_extent, batch, part,
                       visual_provider=None, visual_plan=None, capacity=None, require_visual_dependencies=True):
    from openclass_core.services.google_sources.turn_evidence import bind_citation_numbers

    selected_visuals = visual_provider.for_units(set(part.unit_ids)) if visual_provider is not None else []
    if require_visual_dependencies:
        batch, part, selected_visuals = _add_optional_pdf_context(batch, part, selected_visuals, visual_provider, capacity)
    scoped = requirement.model_copy(deep=True)
    scoped.source_grounding.reading_notes = []
    scoped.source_grounding.frozen_evidence = bind_citation_numbers(batch.evidence_items)
    ranges = {(item.source_ingestion_id, item.page_range) for item in batch.evidence_items}
    sources = {item.source_ingestion_id for item in batch.evidence_items}
    scoped.source_grounding.confirmed_references = [reference for reference in scoped.source_grounding.confirmed_references
        if reference.source_ingestion_id in sources and (reference.scope_kind != "retrieved_range"
            or (reference.source_ingestion_id, reference.page_range) in ranges)]
    # A previous analysis/caption is never a replacement for the actual graphic.
    scoped.source_grounding.frozen_visual_evidence = []
    available_ids = {item.id for item in batch.evidence_items}
    if require_visual_dependencies and any(not set(visual.metadata.get("dependency_unit_ids", [])) <= available_ids for visual in selected_visuals):
        raise OriginalSourceDependencyError("A cross-page visual is missing its original source dependencies in this writer input")
    if not require_visual_dependencies:
        selected_visuals = [visual for visual in selected_visuals if visual.metadata.get("source_unit_id") in available_ids]
    manifest = []
    if capacity is not None:
        capacity.check(batch)
    if selected_visuals:
        # Load at most one candidate crop beyond the bounded input. A chapter
        # with many graphics must not allocate every crop before checking size.
        images, additional = [], []
        known_hashes = {_image_digest(image) for image in batch.model_image_inputs}
        for visual in selected_visuals:
            image = visual_provider.image_inputs_for([visual.visual_id])[0]
            digest = _image_digest(image)
            if digest not in known_hashes:
                additional.append(image)
                if capacity is not None:
                    capacity.check(batch, extra_images=additional)
                known_hashes.add(digest)
            images.append(image)
        batch = batch.with_verified_visuals(selected_visuals, images)
        model_images = list(batch.model_image_inputs)
        positions = {_image_digest(image): index for index, image in enumerate(model_images)}
        planned = {item.visual_id: item for item in visual_plan.items}
        for visual in selected_visuals:
            placement = planned.get(visual.visual_id)
            if placement is None:
                raise ValueError("A prepared original visual has no frozen insertion identity")
            manifest.append({"visual_id": visual.visual_id, "marker": placement.marker,
                "kind": visual.kind, "source_unit_id": visual.metadata.get("source_unit_id"),
                "content_hash": visual.content_hash, "image_index": positions[visual.content_hash],
                "source_range": visual.metadata.get("source_range"),
                "crop_pixel_bbox": visual.metadata.get("crop_pixel_bbox"),
                "visual_group_id": visual.metadata.get("visual_group_id"),
                "dependency_unit_ids": visual.metadata.get("dependency_unit_ids", []),
                "representation": "verified_original_visual", "required": True,
                "board_presentation": placement.reviewed_redraw.form if placement.reviewed_redraw else "original"})
    else:
        model_images = list(getattr(batch, "model_image_inputs", batch.image_inputs))
    input_manifest = {"representation": "original_source_input", "primary_unit_ids": part.unit_ids,
        "context_unit_ids": part.context_ids, "original_heading": part.heading,
        "source_units": [{"id": item.id, "source_id": item.source_ingestion_id,
            "source_content_hash": item.metadata.get("source_content_hash"),
            "source_version": item.metadata.get("source_version"),
            "catalog_version": item.metadata.get("catalog_version"),
            "source_range": item.metadata.get("source_range"),
            "content_unit_sha256": item.metadata.get("content_unit_sha256") or item.metadata.get("page_image_sha256")}
            for item in batch.evidence_items],
        "image_sha256": [_image_digest(image) for image in model_images],
        "image_manifest": batch.image_manifest}
    request = BoardGenerationExecutionRequest(requirement=scoped, teaching_plan=teaching_plan,
        content_extent=content_extent, image_inputs=model_images, visual_manifest=manifest,
        preserve_image_bytes=bool(model_images), original_source_manifest=input_manifest)
    return batch, request

def generate_original_board(*, adapter, delivery, requirement, teaching_plan, content_extent="article",
                            capacity=None, visual_provider=None, visual_plan=None, max_document_bytes=2 * 1024 * 1024,
                            is_cancelled=None, on_activity=None, write_original_fragment=None, contextual_ids=()):
    from openclass_core.services.original_source_delivery import bind_original_source_batch, combine_original_batches
    capacity = capacity or OriginalInputCapacity()
    activity, input_parts, completed, omitted, missing = [], [], [], [], []
    last_turn = None
    contextual_ids = set(contextual_ids)

    def writing_target(part):
        if not contextual_ids:
            return part
        primary = [identity for identity in part.unit_ids if identity not in contextual_ids]
        context = list(dict.fromkeys([*part.context_ids, *(identity for identity in part.unit_ids if identity in contextual_ids)]))
        return replace(part, unit_ids=primary, context_ids=context)

    def write(part, batch, *, fragmented):
        nonlocal last_turn
        _cancelled(is_cancelled)
        part = writing_target(part)
        if not part.unit_ids:
            return
        prepared, request = _request_for_batch(requirement=requirement, teaching_plan=teaching_plan,
            content_extent="section" if fragmented else content_extent, batch=batch, part=part,
            visual_provider=visual_provider, visual_plan=visual_plan, capacity=capacity)
        capacity.check(prepared)
        from openclass_core.services.board_visual_insertion import retain_original_visual_positions
        selected_ids = {item["visual_id"] for item in request.visual_manifest}
        expected_visuals = visual_provider.for_units(set(part.unit_ids)) if visual_provider is not None else []
        unavailable = [visual.visual_id for visual in expected_visuals if visual.visual_id not in selected_ids]
        fragment_visual_plan = (replace(visual_plan, items=tuple(
            item for item in visual_plan.items if item.visual_id in selected_ids))
            if visual_plan is not None else None)
        with bind_original_source_batch(prepared):
            from .teaching_agent.tasks import generate_reviewed
            turn, content = (write_original_fragment(request, prepared) if write_original_fragment is not None
                else generate_reviewed(adapter, request, is_cancelled=is_cancelled, on_activity=on_activity))
        _cancelled(is_cancelled)
        if fragment_visual_plan is not None:
            content, skipped = retain_original_visual_positions(content, plan=fragment_visual_plan)
            unavailable.extend(skipped)
        if not content.strip():
            raise OriginalFragmentUnavailable("The original-source writer returned an empty final fragment")
        from openclass_core.services.rich_document import looks_like_html_content
        if looks_like_html_content(content):
            raise OriginalFragmentUnavailable("The original-source writer returned HTML instead of board Markdown")
        if sum(len(value.encode()) for value in completed) + len(content.encode()) > max_document_bytes:
            raise RuntimeError("The completed board exceeds the configured document size limit")
        last_turn = turn
        omitted.extend(unavailable)
        activity.extend(getattr(turn, "activity", []))
        start = sum(len(value) for value in completed) + 2 * len(completed)
        input_parts.append({**request.original_source_manifest, "output_start": start,
            "output_end": start + len(content.strip()), "output_sha256": hashlib.sha256(content.strip().encode()).hexdigest()})
        completed.append(content.strip())

    # Accumulate only up to one real call's capacity plus the next reader batch.
    # The six-page reader limit is never treated as a board-writer page limit.
    buffered = []
    iterator = iter(delivery.iter_batches())
    for batch in iterator:
        _cancelled(is_cancelled)
        candidate = combine_original_batches([*buffered, batch])
        try:
            part = GenerationPart(unit_ids=_unit_ids(candidate))
            prepared, _request = _request_for_batch(requirement=requirement, teaching_plan=teaching_plan,
                content_extent=content_extent, batch=candidate, part=part,
                visual_provider=visual_provider, visual_plan=visual_plan, capacity=capacity,
                require_visual_dependencies=False)
            capacity.check(prepared)
        except OriginalInputCapacityError:
            planning_batches = chain(buffered, (batch,), iterator)
            break
        buffered.append(batch)
    else:
        if not buffered:
            raise ValueError("No authorized original units are available for board generation")
        combined = combine_original_batches(buffered)
        try:
            write(GenerationPart(unit_ids=_unit_ids(combined)), combined, fragmented=False)
        except Exception as error:
            if not is_capacity_failure(error):
                raise
            # A provider-declared input bound can be narrower than local byte
            # bounds. Re-read the originals; never compact them into summaries.
            planning_batches = iter(delivery.iter_batches())
            buffered.clear()
        else:
            return _result(last_turn, completed, activity, input_parts, omitted, missing)
    unit_sources, unit_order, structural = {}, [], []
    for batch in planning_batches:
        _cancelled(is_cancelled)
        ids = _unit_ids(batch)
        if any(identity in unit_sources for identity in ids):
            raise OriginalSourceDependencyError("Original planning received duplicate source units")
        unit_sources.update((item.id, item.source_ingestion_id) for item in batch.evidence_items)
        unit_order.extend(ids)
        def plan_bounded(original_batch):
            _cancelled(is_cancelled)
            try:
                capacity.check(original_batch)
                return plan_original_batch(original_batch, adapter=adapter, learning_requirement=requirement,
                    is_cancelled=is_cancelled, on_activity=on_activity)
            except Exception as error:
                if not is_capacity_failure(error):
                    raise
                original_ids = _unit_ids(original_batch)
                if len(original_ids) < 2:
                    raise OriginalSourceDependencyError(
                        "One original unit cannot fit the structural planning channel; no summary was substituted"
                    ) from error
                middle = len(original_ids) // 2
                controls = []
                for subgroup in (original_ids[:middle], original_ids[middle:]):
                    supplied = set()
                    for smaller in delivery.iter_batches(unit_ids=set(subgroup)):
                        supplied.update(_unit_ids(smaller))
                        controls.extend(plan_bounded(smaller))
                    if supplied != set(subgroup):
                        raise OriginalSourceDependencyError("Structural planning did not receive every requested original unit")
                return controls
        structural.extend(plan_bounded(batch))
    buffered.clear()
    parts = resolve_original_parts(structural, unit_sources)
    order = {identity: index for index, identity in enumerate(unit_order)}

    def read_part(part):
        if visual_provider is not None:
            visual_dependencies = {identity for visual in visual_provider.for_units(set(part.unit_ids))
                for identity in visual.metadata.get("dependency_unit_ids", [])}
            if hasattr(visual_provider, "context_for_units"):
                visual_dependencies.update(visual_provider.context_for_units(part.unit_ids))
            if not visual_dependencies <= unit_sources.keys() | getattr(visual_provider, "context_batches", {}).keys():
                raise OriginalSourceDependencyError("A visual dependency exceeds the authorized source inventory")
            part.context_ids = sorted((set(part.context_ids) | (visual_dependencies & unit_sources.keys()))
                - set(part.unit_ids), key=order.__getitem__)
        required = set(part.unit_ids) | set(part.context_ids)
        originals = []
        received = set()
        for batch in delivery.iter_batches(unit_ids=required):
            _cancelled(is_cancelled)
            received.update(_unit_ids(batch))
            combined = combine_original_batches([*originals, batch])
            capacity.check(combined)
            originals.append(batch)
        if received != required:
            raise OriginalSourceDependencyError("A final fragment is missing an authorized original dependency")
        return combine_original_batches(originals)

    def execute(part, heading):
        _cancelled(is_cancelled)
        if contextual_ids:
            part = writing_target(part)
            if not part.unit_ids:
                return
            part.context_ids = sorted(set(part.context_ids) | contextual_ids, key=order.__getitem__)
        try:
            original = read_part(part)
            write(part, original, fragmented=True)
        except (OriginalFragmentUnavailable, TimeoutError, ConnectionError, ValidationError):
            delivery.validate_current()
            _cancelled(is_cancelled)
            missing.append(heading)
            if visual_provider is not None:
                omitted.extend(visual.visual_id for visual in visual_provider.for_units(set(part.unit_ids)))
        except Exception as error:
            if not is_capacity_failure(error):
                raise
            if part.inseparable or len(part.unit_ids) < 2:
                raise OriginalSourceDependencyError(
                    "The original units needed together exceed this model channel's actual capacity; no summary or partial board was substituted"
                ) from error
            middle = len(part.unit_ids) // 2
            left, right = part.unit_ids[:middle], part.unit_ids[middle:]
            # Resend boundary originals on both sides. They are read-only
            # dependencies, not copied/generated explanations from prior parts.
            execute(GenerationPart(left, part.heading,
                sorted(set(part.context_ids + [right[0]]) - set(left), key=order.__getitem__)), heading)
            execute(GenerationPart(right, part.heading,
                sorted(set(part.context_ids + [left[-1]]) - set(right), key=order.__getitem__)), heading)

    for index, part in enumerate(parts, start=1):
        execute(part, part.heading or str(index))
    return _result(last_turn, completed, activity, input_parts, omitted, missing)

def _result(last_turn, completed, activity, input_parts, omitted, missing):
    if last_turn is None:
        raise RuntimeError("No complete original-grounded board fragment was generated")
    # Deterministic assembly is not a model pass and receives no alternative
    # factual source. Every output range retains its original input identities.
    return OriginalBoardResult(StructuredBoardGenerationResult(
        thread_id=getattr(last_turn, "thread_id", None) or new_id("originalboard"),
        turn_id=getattr(last_turn, "turn_id", None), final_response="", activity=activity),
        "\n\n".join(completed), input_parts, omitted, missing)

def prepare_single_original_input(requirement, *, owner_user_id, include_images=True, is_cancelled=None, capacity=None):
    """Prepare one bounded original input; never invoke a summarizing role."""
    from openclass_core.services.original_source_delivery import from_frozen_requirement, combine_original_batches
    from openclass_core.services.google_sources.turn_evidence import bind_citation_numbers
    prepared = requirement.model_copy(deep=True)
    grounding = prepared.source_grounding
    if not (grounding.confirmed_references or grounding.frozen_evidence or grounding.frozen_visual_evidence or grounding.reading_notes):
        return (prepared, None)
    delivery = from_frozen_requirement(requirement, owner_user_id, is_cancelled=is_cancelled)
    capacity = capacity or OriginalInputCapacity()
    batches = []
    for batch in delivery.iter_batches():
        _cancelled(is_cancelled)
        combined = combine_original_batches([*batches, batch])
        capacity.check(combined)
        if combined.image_inputs and (not include_images):
            raise ValueError('The selected model cannot read the original source images')
        batches.append(batch)
    if not batches:
        raise ValueError('The selected source has no authenticated original carrier')
    batch = combine_original_batches(batches)
    grounding.reading_notes = []
    grounding.frozen_evidence = bind_citation_numbers(batch.evidence_items)
    grounding.frozen_visual_evidence = []
    return (prepared, batch)
