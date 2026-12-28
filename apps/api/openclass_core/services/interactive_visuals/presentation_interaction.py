"""Connect an evidenced reader adjustment to a renderer that can actually operate it."""

from __future__ import annotations

import json
from .presentation_planning import ReaderAdjustment


def interaction_choice(plan, outline, rows, capabilities):
    goal = outline[plan.outline_goal - 1] if plan.outline_goal and plan.outline_goal <= len(outline) else {}
    if goal.get("model_id"):
        plan = plan.model_copy(update={"model_id": goal["model_id"]})
    if plan.choice == "quiz":
        return plan
    adjustments = plan.adjustments
    if adjustments is None and plan.outline_goal and plan.outline_goal <= len(outline):
        adjustments = [ReaderAdjustment.model_validate(item) for item in goal.get("adjustments", [])]
    process = plan.relationship == "process" or (
        goal.get("needs_process") and plan.relationship != "computed" and plan.adjustments != []
    )
    # Preserve an explicitly chosen registered view. The author must still
    # demonstrate its controls and trajectory before the result can be retained.
    if plan.choice == "json-render" and "json-render" in capabilities:
        if plan.missing_behavior:
            if "experiment" not in capabilities:
                return plan.model_copy(update={"choice": "text", "adjustments": []})
            return plan.model_copy(update={"choice": "experiment", "adjustments": adjustments})
        return plan.model_copy(update={"adjustments": adjustments,
                                      "relationship": "process" if process else plan.relationship})
    if process and "experiment" in capabilities:
        retained = rows.get(plan.existing_anchor, {}).get("representation", {})
        if plan.choice != "existing" or not retained.get("timeline"):
            return plan.model_copy(update={"choice": "experiment", "adjustments": adjustments})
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
    if (plan.choice == "scene" and plan.relationship == "spatial" and "json-render" in capabilities
            and not plan.missing_behavior):
        return plan.model_copy(update={"choice": "json-render", "adjustments": adjustments})
    if plan.relationship == "computed" and "calculator" in capabilities:
        choice = "calculator"
    elif choice not in {"experiment", "openui", "calculator"}:
        choice = next((name for name in ("experiment", "openui") if name in capabilities), choice)
    return plan.model_copy(update={"adjustments": adjustments, "choice": choice})


def coordinated_choices(choices, sections, allowed):
    """Combine compatible plans before creating graphics. Never infer identity from labels alone."""
    groups, result = {}, []
    for plan in choices:
        section = sections.get(plan.anchor)
        key = (section, plan.model_id, plan.relationship, plan.choice)
        if (not plan.model_id or not plan.model_id.strip() or not plan.adjustments
                or plan.choice not in {"calculator", "experiment", "openui", "json-render"}
                or section is None or any(sections.get(a) != section for a in plan.evidence)
                or not allowed(section, [plan.observation, plan.instruction], plan.choice)):
            result.append(plan)
            continue
        if key not in groups:
            groups[key] = len(result)
            result.append(plan)
            continue
        slot = groups[key]
        first = result[slot]
        inputs = list(first.adjustments)
        for adj in plan.adjustments:
            if adj not in inputs:
                inputs.append(adj)
        instructions = first.instruction + "\n" + plan.instruction
        observation = first.observation + " / " + plan.observation
        if len(inputs) > 16 or len(instructions) > 2400 or len(observation) > 800:
            result.append(plan)
            continue
        combined = first.model_copy(update={
            "adjustments": inputs, "instruction": instructions, "observation": observation,
            "evidence": list(dict.fromkeys([*first.evidence, *plan.evidence])),
        })
        combined._linked_goals = list(dict.fromkeys(g for g in [*first.linked_goals, plan.outline_goal]
                                                     if g and g != combined.outline_goal))
        result[slot] = combined
    return result


def interaction_instruction(plan):
    instruction = plan.instruction
    if plan.missing_behavior:
        instruction += "\nRequired behavior beyond registered views: " + plan.missing_behavior
    if not plan.adjustments:
        return instruction
    return (
        instruction + "\nOperate these independent inputs in the same scene. Each change must produce "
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
