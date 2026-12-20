"""Resolve only the visual resources tied to the selected lesson."""

from __future__ import annotations

import secrets

from openclass_core.models import BoardDocument
from openclass_core.services.ridoc_v3 import RidocArchiveV3
from .assets import document_artifact_hashes, parse_artifact
from .component_view import component_page, isolated_page
from .components import ComponentArtifact, runtime_name
from .runtime import sandbox_document


def lesson_visuals(archive: RidocArchiveV3, lesson_id: str) -> set[str]:
    lesson = archive.package.lessons.get(lesson_id)
    if lesson is None:
        return set()
    refs = {
        value
        for node in archive.nodes.values()
        if node.lesson_id == lesson_id
        for key in ("document_ref", "before_document_ref", "after_document_ref")
        if (value := getattr(node, key, None))
    }
    refs.update(state.document_ref for state in archive.document_states.values() if state.lesson_id == lesson_id)
    refs.update(ref for branch in lesson.branches.values() for ref in branch.replay_document_refs.values())
    return {
        digest
        for ref in refs
        for digest in document_artifact_hashes(BoardDocument.model_validate(archive.documents[ref]))
    }


def visual_view(archive: RidocArchiveV3, digest: str) -> dict[str, object]:
    artifact = parse_artifact(archive.assets[digest], digest)
    channel = secrets.token_hex(16)
    if isinstance(artifact, ComponentArtifact):
        page = component_page(artifact, archive.assets.__getitem__, channel=channel)
        srcdoc = isolated_page(
            page,
            channel,
            local_binary=runtime_name(artifact.spec) in {"json-render-three", "json-render-image", "json-render-pdf"},
        )
    else:
        srcdoc = sandbox_document(artifact, channel=channel)
    return {
        **({"spec":artifact.spec.model_dump(mode="json")} if isinstance(artifact,ComponentArtifact) and artifact.spec.engine=="activity" else {}),
        "channel": channel,
        "title": artifact.spec.title,
        "description": artifact.spec.description,
        "preview_png": artifact.preview_png,
        "srcdoc": srcdoc,
    }
