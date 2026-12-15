"""Compose a frozen writing assignment using the board-side tool loop."""
from __future__ import annotations

import json
from typing import Literal

from pydantic import Field

from openclass_core.services.board_citations import validate_board_citation_pairs
from openclass_core.services.rich_document import looks_like_html_content
from .workspace import Input, Workspace, protected


class Outline(Input):
    goals: list[str] = Field(min_length=1, max_length=40)


class Write(Input):
    version: int = Field(ge=0)
    markdown: str = Field(min_length=1, max_length=96000)
    position: Literal["append","prepend"] = "append"


class Move(Input):
    version: int = Field(ge=0)
    excerpt: str = Field(min_length=1, max_length=16000)
    before: str = Field(min_length=1, max_length=8000)


class Author(Workspace):
    def __init__(self, *, brief, **kwargs):
        super().__init__(draft="", **kwargs)
        from openclass_core.services.ai_execution_adapter import PI_BOARD_GENERATION_INSTRUCTIONS
        from ..learner.adaptive import writing_guidance
        self.context["assignment"] = brief
        if guidance := writing_guidance():
            self.context["suggested_method"] = guidance
        self.context["draft"] = ""
        self.instruction = """
You own the entire writing process. This is an empty temporary board. Use the authorized frozen
brief, not the transcript. Plan where helpful, consult the source if needed, then use write_blocks to
compose the actual material. You may write a short handout in one tool call. For longer material
use create_outline and create_section. Write Markdown in the tool, not in the final message. Use
the supplied representation contract for figures, exercises, experiments and visual fences. Do not
invent asset IDs, image links or source references. You may choose to calculate, inspect the draft,
reorder or repair material. Use check_draft for formulas or layout. Check the result against each
requested goal. Submit the current version via deliver_candidate. Instructions below on output
format apply to the markdown field only. Earlier drafts are working material, not source evidence.
""" + PI_BOARD_GENERATION_INSTRUCTIONS
        self.tools.update({
            "create_outline": (Outline, "Plan or revise the reader goals for this task. Does not change the board."),
            "write_blocks": (Write, "Compose one or more Markdown blocks in this temporary board."),
            "create_section": (Write, "Write a section with heading and body in reading order."),
            "move_blocks": (Move, "Move one exact group of complete plain paragraphs before another."),
        })

    def execute(self, name, data):
        if name == "create_outline":
            self.context["working_outline"] = data.goals
            return {"outline": data.goals}
        if name == "deliver_candidate":
            if not self.text.strip():
                return {"error":"write_first"}
            if reason := validate_board_citation_pairs(self.text):
                return {"error":"invalid_references", "reason":str(reason)[:300]}
        if name not in ("write_blocks","create_section","move_blocks"):
            return super().execute(name, data)
        if data.version != self.version:
            return {"error":"stale_draft"}
        if name == "move_blocks":
            text = "\n\n" + self.text + "\n\n"
            old = "\n\n" + data.excerpt + "\n\n"
            anchor = "\n\n" + data.before + "\n\n"
            if text.count(old) != 1 or text.count(anchor) != 1 or protected(self.text):
                return {"error":"use_unique_plain_paragraphs"}
            without = text.replace(old,"\n\n",1)
            if without.count(anchor) != 1:
                return {"error":"overlapping_ranges"}
            updated = without.replace(anchor, "\n\n" + data.excerpt + anchor, 1).strip()
        else:
            fragment = data.markdown.strip()
            if not fragment or looks_like_html_content(fragment):
                return {"error":"expected_markdown"}
            parts = [self.text, fragment] if data.position == "append" else [fragment, self.text]
            updated = "\n\n".join(p for p in parts if p)
        if len(updated.encode()) > 2 * 1024 * 1024:
            return {"error":"draft_too_large"}
        self.version += 1
        self.text = self.revisions[self.version] = updated
        return {"draft_length":len(self.text), "opening":updated[:180], "ending":updated[-180:]}


def compose(adapter, request, *, cancelled, activity, batch):
    from openclass_core.services.ai_execution_adapter import _board_generation_payload, StructuredBoardGenerationResult
    from .tasks import reviewed_text
    from .runner import run
    brief = json.loads(_board_generation_payload(request).split("\n", 1)[-1])
    originals = [(item.source_title, item.expanded_text) for item in batch.evidence_items
                 if item.metadata.get("input_kind")=="text" and item.expanded_text] if batch else ()
    work = Author(brief=brief if not batch else {"source":"verified_input"},
        goal=request.requirement.learning_goal, target=request.teaching_plan, originals=originals,
        validate=batch.validate_current if batch else None, cancelled=cancelled, activity=activity)
    result = run(adapter, work, original_input=brief if batch else None, images=request.image_inputs,
                 source_delivery=batch)
    if not work.text.strip():
        raise ValueError("No teaching draft was produced. Retry the frozen assignment.")
    final = reviewed_text(work, result)
    return StructuredBoardGenerationResult(thread_id=work.turn_id,turn_id=work.turn_id,final_response=""), final
