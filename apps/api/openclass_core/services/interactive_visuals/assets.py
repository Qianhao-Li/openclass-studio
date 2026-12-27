"""Content-addressed assets used by portable board visualizations."""

from __future__ import annotations

import hashlib
import json
import re

from .components import ComponentArtifact
from .models import InteractiveVisualArtifact

HASH = re.compile(r"^[a-f0-9]{64}$")
MAX_BYTES = 64 * 1024 * 1024


def artifact_bytes(artifact: InteractiveVisualArtifact | ComponentArtifact) -> bytes:
    raw = json.dumps(artifact.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if len(raw) > MAX_BYTES:
        raise ValueError("Interactive resource exceeds the 64 MiB budget")
    return raw


def parse_artifact(raw: bytes, digest: str) -> InteractiveVisualArtifact | ComponentArtifact:
    if len(raw) > MAX_BYTES or not HASH.fullmatch(digest) or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Interactive resource identity is invalid")
    value = json.loads(raw)
    if isinstance(value, dict) and value.get("version") == "1.2":
        return ComponentArtifact.model_validate(value)
    return InteractiveVisualArtifact.model_validate(value)


def document_artifact_hashes(document) -> set[str]:
    result: set[str] = set()
    def visit(node):
        if isinstance(node, list):
            for child in node: visit(child)
        elif isinstance(node, dict):
            if node.get("type") == "interactiveVisualBlock":
                digest = node.get("attrs", {}).get("artifactHash", "")
                if not isinstance(digest, str) or not HASH.fullmatch(digest):
                    raise ValueError("Interactive block has an invalid resource identity")
                result.add(digest)
            visit(node.get("content", []))
    visit(document.content_json)
    return result
