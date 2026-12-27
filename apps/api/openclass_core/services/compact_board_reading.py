"""Keep a compact factual answer readable by the ordinary board teaching pipeline."""

from __future__ import annotations

from openclass_core.models import BoardDocument, LearningRequirementSheet
from openclass_core.services.rich_document import rebuild_document_from_content_json

SINGLE_SENTENCE = "single_sentence"


def prepare_compact_answer(document: BoardDocument, requirement: LearningRequirementSheet) -> tuple[BoardDocument, str]:
    nodes = document.content_json.get("content", [])
    explicit = requirement.output_preference == SINGLE_SENTENCE
    if len(nodes) != 1 or nodes[0]["type"] not in {"heading", "paragraph"}:
        return document, requirement.learning_content if explicit else ""
    block = nodes[0]
    if not explicit:
        return document, ""
    if block["type"] == "heading":
        paragraph = {"type": "paragraph", "content": block.get("content", [])}
        document = rebuild_document_from_content_json(document, {**document.content_json, "content": [paragraph]})
    return document, requirement.learning_content or requirement.learning_goal
