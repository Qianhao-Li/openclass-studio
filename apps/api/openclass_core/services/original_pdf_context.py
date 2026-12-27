"""Read the next physical page within a current explicit PDF reference."""
from __future__ import annotations

from openclass_core.models import SelectionRef, SourceRange
from openclass_core.services.google_sources.config import GoogleSourceError
from openclass_core.services.source_content_contract import SourceReadResult, verified_read_evidence
from openclass_core.services.source_content_scope import allows_pdf_context
from openclass_core.services.source_range_reader import SourceRangeReadError, read_source_range_for_ai


def read_adjacent_pdf_page(delivery, anchor, step):
    from openclass_core.services.original_source_delivery import original_batch

    receipt = anchor.metadata.get("source_read_receipt") or {}
    if (receipt.get("allow_pdf_context") is not True or not verified_read_evidence(anchor)
            or not allows_pdf_context(receipt.get("authorized_range"))
            or receipt.get("owner_user_id") != delivery.owner_user_id
            or receipt.get("package_id") != delivery.package_id):
        return None
    current_page = anchor.metadata.get("page_start")
    if type(current_page) is not int or step not in (-1, 1) or current_page + step < 1:
        return None
    page = current_page + step
    delivery.validate_current()
    scope = SourceRange(kind="pdf_pages", start=page, end=page)
    owner, package = delivery.owner_user_id, delivery.package_id
    source_id = anchor.source_ingestion_id
    try:
        if receipt["role"] == "original_range_reader":
            from openclass_core.services.source_evidence_store import source_evidence_store
            from openclass_core.services.source_structure_store import source_structure_store

            source = (delivery.source_store or source_evidence_store).get_source(
                owner_user_id=owner, package_id=package, source_id=source_id)
            structure = (delivery.structure_store or source_structure_store).get_structure(
                owner_user_id=owner, package_id=package, source_id=source_id)
            if source is None or structure is None:
                return None
            selection = SelectionRef(kind="source", excerpt="", source_ingestion_id=source_id,
                source_scope_kind="page_range", source_range=scope, catalog_version=anchor.metadata["catalog_version"],
                source_content_hash=receipt["content_hash"], pdf_context="strict")
            read = read_source_range_for_ai(owner_user_id=owner, package_id=package, source=source,
                structure=structure, chapter=None, selection=selection, is_cancelled=delivery.is_cancelled)
            result = SourceReadResult(evidence_items=read.evidence_items, image_inputs=read.image_inputs,
                image_manifest=read.image_manifest, complete=read.complete)
        else:
            from openclass_core.services.google_sources.service import get_google_source_service
            from openclass_core.services.source_content_reader import read_source_content

            service = delivery.google_service or get_google_source_service(
                store=delivery.source_store, structure_store=delivery.structure_store)
            scope.metadata["read_original_images"] = True
            result = read_source_content(service, owner_user_id=owner, package_id=package,
                source_id=source_id, content_hash=receipt["content_hash"], source_range=scope,
                authorization=receipt["authorization"], grant_id=receipt["grant_id"],
                role="original_source_delivery", is_cancelled=delivery.is_cancelled)
    except (GoogleSourceError, SourceRangeReadError, OSError):
        # A missing neighbor is local. A changed original or cancelled turn
        # still fails the original delivery's own validation.
        delivery.validate_current()
        return None
    delivery.validate_current()
    if not result.complete or result.missing or len(result.evidence_items) != 1 or len(result.image_inputs) != 1:
        return None
    item = result.evidence_items[0]
    if (item.source_ingestion_id != source_id or item.metadata.get("page_start") != page
            or item.metadata.get("page_end") != page or item.metadata.get("input_kind") != "image"
            or item.metadata.get("source_content_hash") != receipt["content_hash"]
            or item.metadata.get("source_version") != receipt["source_version"]
            or item.metadata.get("catalog_version") != anchor.metadata.get("catalog_version")):
        return None
    return original_batch(result, owner_user_id=owner, package_id=package, deliveries=(delivery,))
