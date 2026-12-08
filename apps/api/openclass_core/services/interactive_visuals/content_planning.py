"""Content planning and one focused correction, completed before the existing freeze boundary."""
from __future__ import annotations

import json
from .model_call import interactive_model_call
from .content_review import check_cancelled, review_content, validation_detail
from .models import PlannedInteractiveVisualSpec
from .planning import normalize_planned_spec


CONTENT_PROMPT = """
FIRST establish the complete content_model, THEN design the visualization around it.
This is a concise inspectable subject model, not private reasoning or an essay about implementation.
Keep the scene focused on the reader's identified adjustments. A parameterized family of states
can use position as a control and expose a continuous trace without inventing phases or timing.
Use the smallest set of entities and independent probes that covers the actual learning operation.
Use a compact model for a small structure, relation or short deterministic process: a few elements and
1–3 useful probes are usually enough. Static content has no invented stages, edges or timeline.
Use detailed for multi-stage, branching, iterative or coupled processes, and whenever the proposed
model has more than two stages, one transition or six probes. Before returning the plan, check that
the union of the probes' covers contains each element, stage and transition ID, and that active stage
IDs actually occur in the probes. Cover every essential part of
the authorized task, including the requested outcome and the assumptions limiting that coverage.
Elements describe the entities/relations/rules needed for understanding, with units and applicability.
Stages describe entry state, evolution and exit condition. Transitions identify every applicable
branch/loop, its guard, and the explicit state handed over (including continuous quantities and jumps).
Initial stages, terminal stages and termination/display horizon must be consistent. Parallel processes
may have several active stages. Changing parameters must recompute decisions and downstream states.
Derive equations or an executable algorithm for the entire process; do not pre-script one trajectory
or leave the computation as 'simulate correctly'. A loop can be described once with its termination
condition; do not enumerate every iteration or every possible numerical trajectory.

Define small independently calculated probes BEFORE code generation. Each probe gives control settings,
an exact timeline coordinate, active stage IDs, expected observations and the derivation/source behind
those expectations. Cover every element and stage. Every transition/branch needs paired before/after
probes under identical parameters, at ordered times, checking the state handoff. Include alternate
paths and terminal outcomes. Reuse one probe to cover multiple related elements. Use control values
reachable from default + n*step (or the declared endpoints). Defaults apply to omitted parameters.
For an interface whose state changes by a learner's selections, use a static content model when
elapsed time is not a variable of the subject. Its timeline is null and every probe has time 0,
including probes for different control settings. When time is modeled, give every probe a time
within [0, timeline.duration] in that timeline's unit and list the active stage IDs at that time.
For choices use the literal values from the declared options in both defaults and probe parameters.
Use meaningful absolute/relative error budgets in the stated units, not permissive tolerances to hide errors.
Static structures can check counts, relationships, geometry or labels; algorithms can check arrays and
state changes. Numerical processes can check derived quantities. Use only JSON scalar or flat-array
observations; choose short ASCII observation keys. Every probe needs at least one expectation.
Record limitations honestly. Never invent essential source conditions or add unrelated material.
For edits, reconstruct and preserve the authorized existing component's model from its specification
and source code, including legacy components without content_model. Apply only the requested change.
For real-time processes stage changes happen at computed event times. Omit timeline.stages when events
are uneven, parameter-dependent, branching or cyclic; runtime labels will use active stage IDs.
For pedagogic stage progress, explicitly model the mapping to equal teaching intervals without implying
real durations. Ensure the timeline covers the requested outcome under the checked scenarios.
"""

CONTENT_RENDER_PROMPT = """
The frozen content_model is the subject-matter contract. Implement its rules, all stages and branches,
handoffs, termination and parameter-dependent outcomes. Use one computed state for both visible geometry/
curves/readouts and returned observations. Never special-case probe inputs or return expected constants
instead of the displayed computation. Preserve the complete task, not just its most dramatic stage.
Return coverage: exactly one binding per content element, stage and transition ID. Each binding names
a CSS selector relative to #oc-scene and the observation keys derived from that visible content.
The selector must resolve to a genuinely visible object/readout at probes covering that ID; shared SVG/
canvas selectors are allowed when they actually draw those objects. Do not bind to hidden metadata.
Bindings may name auxiliary computed quantities. Return these alongside all reference observations;
the actual values and visible content will be included in the implementation review.
For a process, return _stages: [activeStageId, ...] on every render; identifiers must come from the model.
The host shows the corresponding stage labels. Rendering at any time must recompute the appropriate
path and state, including after backward seek and parameter changes. The model's probes are verification
examples, not an animation script. Use the rules to cover values between and beyond the examples.
"""


def plan_content_visual(adapter, *, interface_prompt, instruction, excerpt, images, existing=None,
                        source_delivery=None, is_cancelled=None, on_activity=None, turn_id="interactive-content-planning"):
    from openclass_core.models import AgentActivityEvent
    payload = {"instruction": instruction, "authorized_excerpt": excerpt,
               "existing_spec": existing.spec.model_dump(mode="json") if existing else None,
               "existing_source": existing.source.model_dump(mode="json") if existing else None}
    for attempt in range(2):
        check_cancelled(is_cancelled)
        event = AgentActivityEvent(turn_id=turn_id, stage="execute_role",
            role="interactive_content_planner", label="推演内容、完整阶段与分支" if not attempt else "补全内容与过程模型", status="running")
        if on_activity: on_activity(event)
        try:
            with interactive_model_call(adapter):
                result = adapter.parse_structured(system_prompt=interface_prompt + CONTENT_PROMPT,
                    user_prompt=json.dumps(payload, ensure_ascii=False), schema=PlannedInteractiveVisualSpec,
                    image_inputs=images or None, preserve_image_bytes=bool(images), source_delivery=source_delivery,
                    is_cancelled=is_cancelled, on_activity=on_activity, allow_live_web_search=False)
            check_cancelled(is_cancelled)
            parsed = result.output_parsed
            spec = normalize_planned_spec(PlannedInteractiveVisualSpec.model_validate(
                parsed.model_dump(mode="json") if hasattr(parsed, "model_dump") else parsed))
            if on_activity: on_activity(event.model_copy(update={"status":"completed"}))
            event = AgentActivityEvent(turn_id=turn_id, stage="verify",
                role="interactive_content_reviewer", label="核对原题覆盖、分支与状态衔接", status="running")
            if on_activity: on_activity(event)
            review_content(adapter, phase="model", attempt=attempt + 1, spec=spec, instruction=instruction, excerpt=excerpt,
                images=images, source_delivery=source_delivery, existing=existing,
                is_cancelled=is_cancelled, on_activity=on_activity)
            if on_activity: on_activity(event.model_copy(update={"status":"completed"}))
            return spec
        except Exception as error:
            if on_activity: on_activity(event.model_copy(update={"status":"cancelled" if is_cancelled and is_cancelled() else "failed"}))
            check_cancelled(is_cancelled)
            if attempt or not isinstance(error, ValueError):
                raise
            payload["repair"] = {"issues": validation_detail(error)}
            if "result" in locals():
                previous = result.output_parsed
                payload["repair"]["previous_plan"] = previous.model_dump(mode="json") if hasattr(previous, "model_dump") else previous
    raise AssertionError("unreachable")
