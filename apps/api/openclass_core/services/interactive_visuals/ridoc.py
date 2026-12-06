"""Verify the 3.6 sandbox artifacts and the shared dependencies introduced in 3.7."""
from __future__ import annotations

import hashlib

from openclass_core.models import BoardDocument
from .components import ComponentArtifact
from openclass_core.services.interactive_visuals.assets import document_artifact_hashes, parse_artifact


def has_complex_board_data(archive):
    for document in archive.documents.values():
        stack = [document.get("content_json", {})]
        while stack:
            node = stack.pop()
            attrs = node.get("attrs") or {}
            for name, version in (("tableBinding", 3), ("dataFormula", 2), ("dataReview", 2)):
                rule = attrs.get(name)
                if isinstance(rule, dict) and rule.get("version") == version:
                    return True
            stack.extend(node.get("content", []))
    return False


def prepare_interactive_archive(archive) -> None:
    if archive.manifest.get("spec_version") != "3.8" and has_complex_board_data(archive):
        from openclass_core.services.ridoc_v35 import prepare_range_archive
        prepare_range_archive(archive)
        archive.manifest["spec_version"] = "3.8"
        return
    if archive.manifest.get("spec_version") in {"3.7", "3.8"}:
        return
    roots = {
        digest
        for value in archive.documents.values()
        for digest in document_artifact_hashes(BoardDocument.model_validate(value))
    }
    if not roots:
        return
    if roots - archive.assets.keys():
        from openclass_core.services.ridoc_v3 import RidocV3Error

        raise RidocV3Error("RIDOC is missing an interactive resource")
    component = any(
        isinstance(parse_artifact(archive.assets[digest], digest), ComponentArtifact)
        for digest in roots
    )
    if not component and archive.manifest.get("spec_version") == "3.6":
        return
    from openclass_core.services.ridoc_v35 import prepare_range_archive

    prepare_range_archive(archive)
    archive.manifest["spec_version"] = "3.7" if component else "3.6"


def validate_interactive_archive(archive, *, require_version=False) -> None:
    if require_version and archive.manifest.get("spec_version") != "3.8" and has_complex_board_data(archive):
        from openclass_core.services.ridoc_v3 import RidocV3Error
        raise RidocV3Error("Cross-table calculations and multi-series bindings require RIDOC 3.8")
    from openclass_core.services.ridoc_v3 import RidocV3Error
    required = set()
    for document in archive.documents.values():
        required.update(document_artifact_hashes(BoardDocument.model_validate(document)))
    if required and require_version and archive.manifest.get("spec_version") not in {"3.6", "3.7", "3.8"}:
        raise RidocV3Error("Interactive content requires RIDOC 3.6")
    for digest in required:
        raw = archive.assets.get(digest)
        if raw is None:
            raise RidocV3Error("RIDOC is missing an interactive resource")
        try:
            artifact = parse_artifact(raw, digest)
            if isinstance(artifact, ComponentArtifact):
                if require_version and archive.manifest.get("spec_version") not in {"3.7", "3.8"}:
                    raise ValueError("Declarative components require RIDOC 3.7")
                for dep in artifact.resource_hashes():
                    payload = archive.assets.get(dep)
                    if payload is None or hashlib.sha256(payload).hexdigest() != dep:
                        raise ValueError("Missing or invalid board component dependency")
        except ValueError as error:
            raise RidocV3Error("RIDOC interactive resource failed integrity validation") from error
