"""Refresh checked OpenUI data while preserving the rest of the saved program."""

from .components import ComponentArtifact, ComponentSpec
from .record_literals import update_record_literals


def update_record_view(attrs, binding, prior, current, old_art, art, save):
    if not all(isinstance(a, ComponentArtifact) and a.spec.engine == "openui" for a in (old_art, art)):
        raise ValueError("The linked component no longer contains an OpenUI record array")
    payload = update_record_literals(old_art.spec.payload, binding.record, prior, current)
    if art is not old_art and art.spec.payload != old_art.spec.payload:
        # A scoped AI operation may already have applied the reviewed literal and description.
        # Check the entire bound column against the same saved cells.
        update_record_literals(art.spec.payload, binding.record, current, current)
        return
    if payload != art.spec.payload:
        spec = ComponentSpec.model_validate({**art.spec.model_dump(), "payload": payload})
        attrs["artifactHash"] = save(art.model_copy(update={"spec": spec, "preview_png": ""}))
