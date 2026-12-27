"""Portable, optional pointers to explicitly selected material in this Lesson."""
from __future__ import annotations

from hashlib import sha256
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .ridoc_v3 import RidocDocumentNode, RidocMessageNode, RidocV3ConflictError


class CourseReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    node_id: str = Field(min_length=1, max_length=256)
    relation: Literal["quotes", "uses", "replaces", "recalled"] = "quotes"
    part: Literal["exchange", "question", "answer", "document"]
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    start: int = Field(default=0, ge=0)
    end: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def valid_range(self):
        if self.part in ("question", "answer"):
            if self.end <= self.start:
                raise ValueError("A quoted passage needs an exact range")
        elif self.start or self.end:
            raise ValueError("Whole-node references have no range")
        return self


class CourseReferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1]
    items: list[CourseReference] = Field(min_length=1, max_length=12)


def text_digest(text: str) -> str:
    return sha256(text.encode()).hexdigest()


def exchange_digest(node: RidocMessageNode) -> str:
    return text_digest(text_digest(node.user_message) + text_digest(node.assistant_message))


def saved_references(node) -> list[CourseReference]:
    value = node.decision_metadata.get("course_references")
    if not isinstance(value, dict) or type(value.get("version")) is not int or value["version"] != 1:
        return []
    try:
        return CourseReferences.model_validate(value).items
    except ValueError:
        return []


def resolve_reference(ref: CourseReference, node) -> str | None:
    """Validate against the live node. Never relocate an old range by content search."""
    if ref.part == "document":
        return "" if isinstance(node, RidocDocumentNode) and ref.digest == node.after_document_ref else None
    if not isinstance(node, RidocMessageNode):
        return None
    if ref.part == "exchange":
        return node.user_message + "\n" + node.assistant_message if exchange_digest(node) == ref.digest else None
    value = node.user_message if ref.part == "question" else node.assistant_message
    if ref.end > len(value) or text_digest(value) != ref.digest:
        return None
    return value[ref.start:ref.end]


def selected_references(archive, lesson_id, request):
    refs = []
    for selection in request.selections or ([request.selection] if request.selection else []):
        if selection.kind != "chat" or not (selection.source_commit_id or selection.segment_id):
            continue
        node_id = selection.source_commit_id or selection.segment_id
        node = archive.nodes.get(f"{lesson_id}/{node_id}") if selection.lesson_id in (None, lesson_id) else None
        if node is None:
            raise RidocV3ConflictError("The selected history item is unavailable. Select it again.")
        if selection.segment_id and not selection.source_commit_id:
            if isinstance(node, RidocMessageNode):
                ref = CourseReference(node_id=node.id, part="exchange", digest=exchange_digest(node))
            elif isinstance(node, RidocDocumentNode):
                ref = CourseReference(node_id=node.id, part="document", digest=node.after_document_ref)
            else:
                continue  # Legacy merge events use their existing display projection.
        elif isinstance(node, RidocMessageNode):
            quote = selection.excerpt.strip()
            matches = []
            for part, value in (("question", node.user_message), ("answer", node.assistant_message)):
                if selection.course_part and selection.course_part != part:
                    continue
                start = value.find(quote)
                if quote and start >= 0:
                    if value.find(quote, start + 1) >= 0:
                        matches = []
                        break
                    matches.append(CourseReference(node_id=node.id, part=part, start=start,
                                                   end=start + len(quote), digest=text_digest(value)))
            # The browser can select rendered math/Markdown or repeated text. The learner's
            # selected text remains usable as current input, without a fabricated source link.
            if len(matches) != 1:
                if selection.course_relation != "quotes":
                    raise RidocV3ConflictError("Select an unambiguous passage or the complete history item for this relationship.")
                continue
            ref = matches[0]
        else:
            continue
        ref = ref.model_copy(update={"relation": selection.course_relation})
        if ref not in refs:
            refs.append(ref)
    return tuple(refs)

def content_reference_ids(node):
    """Advisory links for edit previews. Semantic links do not govern document replay."""
    return ((f"course_{r.relation}", r.node_id) for r in saved_references(node))


def reference_views(archive, lesson_id, node, membership, current_document):
    result = []
    for ref in saved_references(node):
        target = archive.nodes.get(f"{lesson_id}/{ref.node_id}")
        value = resolve_reference(ref, target)
        title = None
        if value is not None:
            title = ((target.label if ref.part == "document" else target.user_message)
                     if ref.part in ("document", "exchange") else value)
        original = getattr(target, "document_ref", None) or getattr(target, "after_document_ref", None)
        result.append({"node_id": ref.node_id, "relation": ref.relation, "part": ref.part,
                       "available": value is not None, "label": title[:160] if title else None,
                       "branch": target.branch_name if target else None, "on_path": ref.node_id in membership,
                       "current_board": original == current_document if original else None})
    return result
