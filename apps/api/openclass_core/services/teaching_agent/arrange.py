"""Authorised dialogue changes for the existing M/C history writer."""
from __future__ import annotations

from typing import Literal
from pydantic import Field
from openclass_core.services.diagram_policy import FIGURE_ERROR, text_figure
from openclass_core.services.rich_document import looks_like_html_content
from openclass_core.services.ridoc_learning_sequence import branch_sequence
from openclass_core.services.ridoc_v3 import RidocMessageNode
from .workspace import Input, Workspace


class ExchangeText(Input):
    replace: int = Field(default=0, ge=0, description="1-based original M number to revise, 0 for new.")
    after: int | None = Field(
        default=None,
        ge=0,
        description="New only: insert after original M number, 0 before first, null for end.",
    )
    kind: Literal["lecture", "followup", "summary"] = "followup"
    prompt: str = Field(
        default="", max_length=4000, description="Question or section title. Empty keeps original prompt."
    )
    answer: str = Field(min_length=1, max_length=16000)
    basis: str = Field(
        default="",
        max_length=1000,
        description="Skill followup only: short exact excerpt from this lecture or a preceding answer in the same section.",
    )


class Exchange(ExchangeText):
    board_goal: str = Field(
        default="",
        max_length=12000,
        description="Optional specific board teaching objective, never raw conversation.",
    )


class Script(Input):
    steps: list[Exchange] = Field(default_factory=list)
    total_steps: int | None = Field(
        default=None,
        ge=1,
        description="If multiple batches are needed, planned number of exchanges across the entire assignment.",
    )
    order: list[int] = Field(
        default_factory=list, description="Reordering only. Permutation of all original M numbers."
    )


def authored(node):
    return node.decision_metadata.get(
        "user_message_origin"
    ) == "authored_learning_prompt" or node.assistant_source.startswith(
        ("external_authored_", "pi_authored_")
    )


class Dialogue(Workspace):
    """Read and validate the target branch without a separate model invocation."""
    def __init__(self, turn, action, board, **opts):
        lid = turn.context.lesson_id
        graph = turn.archive.package.lessons[lid]
        seq = branch_sequence(turn.archive, lid)
        self.rows = [
            node for key in seq if isinstance(node := turn.archive.nodes[f"{lid}/{key}"], RidocMessageNode)
        ]
        passages = [
            (
                f"M{i} · " + ("authored" if authored(m) else "keep original question"),
                m.user_message + "\n" + m.assistant_message,
            )
            for i, m in enumerate(self.rows, 1)
        ]
        super().__init__(
            goal=turn.request.message, target=graph.title, passages=passages, validate=turn.check, **opts
        )
        self.tools.pop("deliver_candidate")
        self.action, self.board = action, board

    def validate_script(self, plan):
        if any(text_figure(s.answer) or text_figure(s.prompt) for s in plan.steps):
            return FIGURE_ERROR
        count = len(self.rows)
        if self.action == "order":
            if (
                plan.steps
                or sorted(plan.order) != list(range(1, count + 1))
                or plan.order == sorted(plan.order)
            ):
                return "provide_a_changed_permutation_of_all_turns_only"
            return
        if plan.order or len(plan.steps) < 2:
            return "provide_at_least_two_complete_steps_and_no_order"
        targets = set()
        adds = 0
        for step in plan.steps:
            if (
                not step.answer.strip()
                or looks_like_html_content(step.answer)
                or looks_like_html_content(step.prompt)
            ):
                return "complete_text_only"
            if step.replace:
                n = step.replace
                if n > count or n in targets or step.after is not None:
                    return "invalid_or_repeated_target"
                old = self.rows[n - 1]
                if old.assistant_source == "manual":
                    return "preserve_manual_answers"
                windows = self.read.get(n, {})
                if any(offset not in windows for offset in range(0, len(self.passages[n - 1][1]), 3000)):
                    return f"read_original_turn_{n}_in_full"
                changed = step.prompt.strip() and step.prompt.strip() != old.user_message
                if changed and not authored(old):
                    return "keep_original_student_question"
                if not changed and step.answer.strip() == old.assistant_message:
                    return "unchanged_revision"
                targets.add(n)
            else:
                if not step.prompt.strip() or (step.after or 0) > count:
                    return "new_prompt_and_existing_anchor_required"
                adds += 1
        actual = "mixed" if adds and targets else "add" if adds else "revise"
        if actual != self.action:
            return "expected_" + self.action
        if self.board != any(s.board_goal.strip() for s in plan.steps):
            return "supply_board_goals" if self.board else "no_board_permission"
