"""Connect an evidenced reader adjustment to a renderer that can actually operate it."""

from __future__ import annotations

import json
from .presentation_planning import ReaderAdjustment


def interaction_choice(plan, outline, rows, capabilities):
    adjustments = plan.adjustments
    if adjustments is None and plan.outline_goal and plan.outline_goal <= len(outline):
        goal = outline[plan.outline_goal - 1]
        adjustments = [ReaderAdjustment.model_validate(item) for item in goal.get("adjustments", [])]
    if not adjustments:
        return plan
    choice = plan.choice
    existing = rows.get(plan.existing_anchor, {}).get("representation", {})
    control_ids = {
        item["id"]
        for item in existing.get("controls", [])
        if isinstance(item, dict) and item.get("observable")
    }
    if existing.get("timeline"):
        control_ids.add("timeline")
    if (
        choice == "existing"
        and len(plan.existing_controls) == len(adjustments)
        and len(set(plan.existing_controls)) == len(adjustments)
        and set(plan.existing_controls) <= control_ids
    ):
        return plan.model_copy(update={"adjustments": adjustments})
    if plan.relationship == "computed" and "calculator" in capabilities:
        choice = "calculator"
    elif choice not in {"experiment", "openui", "calculator"}:
        choice = next((name for name in ("experiment", "openui") if name in capabilities), choice)
    return plan.model_copy(update={"adjustments": adjustments, "choice": choice})


def interaction_instruction(plan):
    if not plan.adjustments:
        return plan.instruction
    return (
        plan.instruction + "\nOperate these independent inputs in the same scene. Each change must produce "
        "the specified dependent result while preserving fixed conditions.\n"
        + json.dumps([a.model_dump() for a in plan.adjustments], ensure_ascii=False)
    )


def summarize_gestures(evidence):
    return [
        {
            key: row[key]
            for key in (
                "control_id",
                "action",
                "from",
                "to",
                "observation_key",
                "before",
                "after",
                "scene_changed",
            )
            if key in row
        }
        for row in evidence.get("control_interactions", [])
        if row.get("scene_changed")
    ]
