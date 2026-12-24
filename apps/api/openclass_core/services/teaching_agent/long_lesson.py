"""Schedule bounded Pi sessions under a single version-bound lesson assignment."""

from __future__ import annotations

import os
import subprocess
import time
from contextlib import nullcontext

from openclass_core.models import AgentActivityEvent
from openclass_core.services.codex_app_server import CodexAppServerError
from openclass_core.services.ridoc_v3 import RidocV3ConflictError

from .arrange import Dialogue, Exchange, Script, stages
from .course_skill import REVISION, guide
from .lesson_materials import bind_units, current_units, generate
from .lesson_review import compile_skill, restore_lecture_count, review
from .long_plan import Planner, batch_size, board_frequency, targets


def _notify(job, activity):
    if activity:
        d = job.data
        activity(
            AgentActivityEvent(
                turn_id=job.turn.request.turn_id,
                stage="execute_role",
                role="BoardManager",
                label="Lesson composition",
                metadata=dict(
                    kind="lesson_progress",
                    job_id=job.id,
                    phase=d["stage"],
                    done=len(d["steps"]),
                    total=d.get("total"),
                    batches=d["batches"],
                    boards=len(d["boards"]),
                ),
            )
        )


def _start(job, adapter, dialogue, opts):
    d = job.data
    if "plan" in d:
        return
    added, changed = targets(d["message"], d["action"], len(dialogue.rows))
    wanted = (added or 0) + (changed or 0)
    if changed and changed > len(dialogue.rows):
        raise CodexAppServerError("There are fewer original answers than the requested changes.")
    from openclass_core.services.interface_locale import current_interface_locale

    d["language"] = (
        "zh"
        if any("\u4e00" <= c <= "\u9fff" for c in d["message"])
        else ("fr" if current_interface_locale() == "fr" else "en")
    )
    if (
        d["skill"]
        or getattr(job, "original", None) is not None
        or wanted > batch_size()
        or (d["action"] in {"revise", "mixed"} and changed is None and len(dialogue.rows) > batch_size())
    ):
        work = Planner(dialogue, (added, changed), d["skill"], **opts)
        if getattr(job, "original", None) and d["action"] == "add":
            work.instruction += """
For separately teachable tasks, fill units once during planning. Give each independent
lecture's planned step number and ALL original evidence indices it needs (1-based positions in
verified_input.evidence, not printed page numbers). Include the complete stem, continued parts,
options, figures, solutions and any relevant pages. A page may serve several lectures.
Mark independent only when the lecture and its board can use the originals without any
earlier newly-written board. Never mark a followup or summary independent. When in doubt omit
that mapping: the writer will receive the entire selection. Do not transcribe originals into the plan."""
            if d["board"] and not dialogue.rows and not getattr(job, "handoff", None):
                from .lesson_sections import PLAN
                work.instruction += PLAN
        result = generate(job, adapter, work)
        if not result:
            raise CodexAppServerError("Pi could not finish the lesson outline. Resume the saved assignment.")
        d["plan"] = result.model_dump(mode="json")
        bind_units(job)
        d["total"] = result.additions + len(result.revisions)
        d["size"] = min(result.per_batch, batch_size())
    else:
        d["plan"] = {"topics": []}
        d["size"] = batch_size()
        if added is not None and changed is not None and wanted >= 2:
            d["total"] = wanted
    job.save("dialogue")


def _read_originals(work, numbers):
    """Supply verified full original windows, only to the authorized dialogue editor."""
    selected = []
    for n in numbers:
        if selected and sum(len(r["text"]) for r in selected) + len(work.passages[n - 1][1]) > 26000:
            break
        offset = 0
        while offset is not None:
            from .workspace import Read

            result = work.execute("read_passage", Read(number=n, offset=offset))
            selected.append(result)
            offset = result["next_offset"]
    work.context["authorized_originals"] = selected
    return sorted({s["number"] for s in selected})


def _shrink_timed_out_batch(job, error, count, stage):
    """Only Pi's per-request subprocess timeout can split an unaccepted batch."""
    if (count <= 1 or type(error) is not RuntimeError
            or not isinstance(error.__cause__, subprocess.TimeoutExpired)):
        return False
    job.check()
    d = job.data
    attempts = stage + "_timeouts"
    if d.get(attempts, 0) >= 2:
        return False
    d[attempts] = d.get(attempts, 0) + 1
    d["board_batch_size" if stage == "board" else "size"] = max(1, count // 2)
    job.save(stage)
    return True


def _dialogue(job, adapter, work, opts):
    d = job.data
    prior = [Exchange.model_validate(s) for s in d["steps"]]
    total = d.get("total")
    room = min(d["size"], total - len(prior)) if total else d["size"]
    units = current_units(job)
    work.indexed_lecture = False
    if units:
        # Keep the next response on a single certified reading range.
        for offset in range(room):
            if units.get(str(len(prior) + offset), {}).get("independent"):
                room = max(1, offset)
                break
        work.lesson_indices = list(range(len(prior), len(prior) + room))
        if units.get(str(len(prior)), {}).get("independent"):
            # Only use source locations for a single independent addition on a new course.
            work.indexed_lecture = bool(d["board"] and not work.rows and room == 1 and d["action"] == "add")
            work.instruction += """
This step is a standalone lecture using the assigned originals. Explain its key ideas and
reasoning, identifying every assigned problem and part for the board writer. A preceding board may be in
progress. Do not rely on it, refer to it as finished or repeat its task."""
    previous_targets = {s.replace for s in prior if s.replace}
    remaining = [n for n in d["plan"].get("revisions", []) if n not in previous_targets]
    required = []
    if remaining:
        required = _read_originals(work, remaining[:room])
        room = len(required)
        work.action = "revise"
    elif "revisions" in d["plan"]:
        work.action = "add"
    work.goal = d["message"]
    work.validate = job.check
    if required:
        work.instruction += "\nYour ONLY job this batch is to revise the exact assigned original numbers. Do NOT append until the service assigns additions."
    elif "revisions" in d["plan"]:
        work.instruction += (
            "\nOriginal revisions are complete. This batch is ONLY additions. Never repeat any earlier work."
        )
    work.context.update(
        operation=work.action,
        lesson_plan=d["plan"],
        target_total=total,
        already_written=len(prior),
        next_step=len(prior) + 1,
        max_steps_this_batch=room,
        exact_revisions_this_batch=required,
        recent_steps=d["steps"][-3:],
        recent_board=[v[-900:] for v in list(d["boards"].values())[-2:]],
        already_revised=sorted(previous_targets),
        board_requested=d["board"],
    )
    work.instruction += """
Operate on the original M numbering, which stays fixed across the assignment. Return ONLY this batch.
Produce up to max_steps_this_batch steps, fewer if long. Use total_steps for the WHOLE planned count if
the user needs more than one batch. Do not include any previous step a second time. Follow the outline and
the last completed thought. Give board_goal only when a new increment is needed. Respect any count of
board changes specified per batch. A followup can use the previous board unchanged. For exact_revisions_this_batch use ONLY those targets, in order, supplied in
authorized_originals. In that case omit prompt to retain the original question and use replace=N.
For additions never revise an original. Use 0 for replace and omit after to append. If target_total is set,
finish exactly that many over all calls. No filler or made-up evidence. The service continues automatically."""
    if prior and d["skill"]:
        last_lecture = next((s for s in reversed(prior) if s.kind == "lecture" and not s.replace), None)
        if last_lecture:
            work.context["last_lecture"] = last_lecture.model_dump(mode="json")
    if d["skill"] and work.action != "revise":
        work.context.update(skill="openclass-course", skill_revision=REVISION, teaching=guide("teaching"))
        work.instruction += """
Use the course skill with the platform's arrange_dialogue tool. Flatten each section into a kind=lecture
step (prompt=short title without numbering, answer=direct explanation) followed by zero or more kind=followup
steps (prompt=student question, answer=teacher explanation, basis=exact literal phrase from this section's
lecture or earlier answer). One kind=summary step at the very end of the whole assignment. No other summaries.
Start the lesson with a lecture. Do not ask fictional students to request the teacher's lecture.
Do not use the offline file format or shell. When requested, provide brief board goals with concrete facts."""
    frequency = board_frequency(d["message"]) if d["board"] else None
    if frequency:
        minimum, maximum = frequency
        work.context["allowed_board_goals_this_batch"] = [min(minimum, room), maximum]
        work.instruction += f"\nOnly {min(minimum, room)} to {maximum} steps in this batch may have a board_goal. Leave all others empty, including other lectures. Choose the most useful stages."

    def check(plan):
        if work.action == "order":
            return
        limit = total or plan.total_steps or len(plan.steps)
        if not plan.steps or len(plan.steps) > room or len(prior) + len(plan.steps) > limit or limit < 2:
            return "match_current_batch_size_and_whole_lesson_total"
        revisions = [s.replace for s in plan.steps if s.replace]
        if required and revisions != required[: len(revisions)]:
            return "revise_the_assigned_numbers_in_order"
        if any(n in previous_targets for n in revisions):
            return "already_revised"
        if any(s.board_goal.strip() for s in plan.steps) and not d["board"]:
            return "no_board_permission"
        if frequency:
            goal_count = sum(bool(step.board_goal.strip()) for step in plan.steps)
            if not min(minimum, len(plan.steps)) <= goal_count <= maximum:
                return f"board_goal_count: supply only {min(minimum, len(plan.steps))} to {maximum} board goals; use empty strings on remaining steps"
        merged = prior + plan.steps
        if len({(s.prompt.strip(), s.answer.strip()) for s in merged if not s.replace}) != sum(
            not s.replace for s in merged
        ):
            return "duplicate_exchange_across_batches"
        finished = len(merged) == limit
        if finished and d["board"] and not any(s.board_goal.strip() for s in merged):
            return "supply_board_goals"
        if d["skill"]:
            try:
                compile_skill([s.model_copy() for s in merged], complete=finished, lang=d["language"])
            except ValueError as exc:
                return str(exc)[:250]
        return None

    work.batch_check = check
    try:
        result = generate(job, adapter, work)
    except RuntimeError as exc:
        if total and _shrink_timed_out_batch(job, exc, room, "dialogue"):
            return
        raise
    if not result:
        # A provider can run out of output before a long batch is complete.
        # Retry only the unaccepted part and keep the same original numbers.
        if room > 1 and total and d.get("sizing_attempts", 0) < 2:
            d["size"] = max(1, room // 2)
            d["sizing_attempts"] = d.get("sizing_attempts", 0) + 1
            job.save("dialogue")
            return
        raise CodexAppServerError("Pi did not complete this batch. Resume the lesson to retry it.")
    d["sizing_attempts"] = 0
    if result.order:
        d.update(order=result.order, total=0)
    else:
        d["total"] = total or result.total_steps or len(result.steps)
        d["steps"].extend(s.model_dump(mode="json") for s in result.steps)
    d["batches"] += 1
    job.save("dialogue")


def _board_budget(data, indices):
    """Give one unsplittable recovery a bounded deadline. Respect tighter outer limits."""
    from openclass_core.services.ai_call_budget import AICallBudget, bind_ai_call_budget, current_ai_call_budget

    if (len(indices) != 1 or current_ai_call_budget() is not None
            or os.getenv("OPENCLASS_PI_REQUEST_TIMEOUT_SECONDS", "").strip()
            or not (data.get("board_timeouts") or data.get("single_board_timeout") == indices[0])):
        return nullcontext()
    return bind_ai_call_budget(AICallBudget(time.monotonic() + 1200, 32000, 256000))


def _boards(job, adapter, document, opts):
    d = job.data
    missing = [i for i, s in enumerate(d["steps"]) if s["board_goal"].strip() and str(i) not in d["boards"]]
    while missing:
        repair = d.get("repair")
        size = min(d["size"], d.get("board_batch_size", d["size"]))
        originals = d.get("board_originals", {})
        indices = [repair["index"]] if repair else missing[:size]
        if not repair:
            # Keep a reviewed source independently patchable even when several
            # different lecture goals were corrected in the same review.
            for offset, i in enumerate(indices):
                if len(originals.get(str(i), "")) >= 2000:
                    indices = indices[:max(1, offset)]
                    break
        job.save("board")
        _notify(job, opts["activity"])
        selected = Script(steps=[Exchange.model_validate(d["steps"][i]) for i in indices])
        earlier = [d["boards"][k][-1000:] for k in sorted(d["boards"], key=int) if int(k) < indices[0]]
        previous = [d.get("board_originals", {}).get(str(i), "") for i in indices]
        try:
            with _board_budget(d, indices):
                increments = stages(
                    job.turn, selected, adapter, document, opts, prior=earlier[-2:], repair=repair, previous=previous, positions=indices
                )
        except RuntimeError as exc:
            if len(indices) == 1 and type(exc) is RuntimeError and isinstance(exc.__cause__, subprocess.TimeoutExpired):
                job.check()
                d["single_board_timeout"] = indices[0]
                job.save("board")
                raise
            if _shrink_timed_out_batch(job, exc, len(indices), "board"):
                continue
            raise
        if d.get("single_board_timeout") in indices:
            d.pop("single_board_timeout", None)
        for i in indices:
            d.get("board_originals", {}).pop(str(i), None)
        d.pop("repair", None)
        d["boards"].update({str(indices[i]): text for i, text in increments.items()})
        job.save("board")
        missing = [i for i in missing if i not in indices]


def compose(job, adapter, document, activity, cancelled):
    d = job.data
    from .lesson_pipeline import overlap, synchronized
    activity = synchronized(activity)
    opts = dict(activity=activity, cancelled=cancelled)

    def writer():
        work = Dialogue(job.turn, d["action"], d["board"], **opts)
        work.goal = d["message"]
        work.validate = job.check
        return work

    course = writer()
    job.check()
    _notify(job, activity)
    _start(job, adapter, course, opts)
    if not course.rows and getattr(adapter, "native_teaching", False) is True:
        from .lesson_sections import compose_independent
        compose_independent(job, adapter, document, opts)
    while True:
        job.check()
        if d["board"]:
            if overlap(job, lambda part: _boards(part, adapter, document, opts),
                       lambda part: _dialogue(part, adapter, writer(), opts)):
                _notify(job, activity)
                continue
            _boards(job, adapter, document, opts)
        if d.get("total") is not None and len(d["steps"]) == d["total"]:
            break
        job.save("dialogue")
        _notify(job, activity)
        _dialogue(job, adapter, writer(), opts)
    if restore_lecture_count(job, adapter, opts):
        _boards(job, adapter, document, opts)
    if d["skill"] or d["batches"] > 1 or getattr(job, "original", None):
        while not review(job, adapter, opts, course.rows):
            _boards(job, adapter, document, opts)
    script = Script.model_validate(dict(steps=d["steps"], order=d.get("order", [])))
    if d["skill"]:
        compile_skill(script.steps, complete=True, lang=d["language"])
    if d["action"] != "order":
        replacements = [s.replace for s in script.steps if s.replace]
        if len(script.steps) < 2 or len(set(replacements)) != len(replacements):
            raise RidocV3ConflictError("Incomplete or duplicate lesson changes.")
        if "revisions" in d["plan"] and replacements != d["plan"]["revisions"]:
            raise RidocV3ConflictError("Missing assigned revisions.")
        if set(map(int, d["boards"])) != {i for i, s in enumerate(script.steps) if s.board_goal.strip()}:
            raise RidocV3ConflictError("Unfinished board stages.")
    job.save("saving")
    _notify(job, activity)
    return script, {int(k): v for k, v in d["boards"].items()}
