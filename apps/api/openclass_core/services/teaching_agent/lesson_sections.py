"""Freeze disjoint board assignments and let the teacher explain the verified worked example."""
from __future__ import annotations

from collections import deque
from threading import Event

from pydantic import Field

from openclass_core.services.ai_call_budget import current_ai_call_budget
from openclass_core.services.board_citations import (
    _collect_definitions, _rewrite_markers, validate_board_citation_pairs,
)
from openclass_core.services.chat.prompts.board_roles import TEACHER_ROLE
from openclass_core.services.codex_app_server import CodexAppServerError
from openclass_core.services.rich_document import is_document_empty
from openclass_core.services.ridoc_v3 import RidocV3ConflictError

from . import lesson_pool
from .arrange import Dialogue, Exchange, Script, stages
from .checkpoints import digest
from .course_skill import guide
from .lesson_materials import current_units, generate
from .lesson_pipeline import _private
from .lesson_review import compile_skill
from .long_plan import board_frequency
from .workspace import Calculate, Input


PLAN = """
For a new lesson split standalone lectures into independent board assignments in units[].parts.
Do this whenever the board and the lectures have a clear mapping to the source. Within each unit:
- List ALL requested board items exactly once in original order. Each part gets its own writer.
  For a collection of problems, give every long problem, proof and focus example its own part.
  Batch only adjacent very short items. Keep shared
  prerequisites and dependent subparts together. A single independent item is one part.
- goal is a BRIEF, self-contained board assignment in the lesson language: exact item numbers,
  page/table/diagram locators, required methods, detail level and any restrictions. It is the only
  instruction passed to that writer. Do not transcribe, solve or include raw messages here.
- evidence gives 1-based original indices for the part, inside the unit evidence. Include every
  page of the item, choices, data, figures, solutions, and shared context. Empty means whole unit.
- Set focus=true on the part for the requested in-depth lecture. At most one part per unit
  may have figure=true for a requested native diagram. Do not invent an interaction.
Use empty parts when earlier teaching is required, for revisions, followups, summaries, when
the board is not requested for this lecture or when the intended scope is unclear.
In a new lesson with standalone original exercises, assign each independent lecture a unit AND
populate its parts even if there is just one. Verify that the ordered parts cover every requested
item and its answer pages. A closing summary needs no part. Do not solve exercises during planning.
Do not create extra dialogue nodes for the parts. The final summary always follows the worked items."""


class Explanation(Input):
    prompt: str = Field(default="", max_length=4000, description="Short, distinct lecture title.")
    answer: str = Field(default="", max_length=16000, description="Complete teaching explanation of the assigned focus.")
    calculations: list[Calculate] = Field(default_factory=list, max_length=12)


def assignments(job):
    """Only the contiguous, fully authorized prefix may cross the execution barrier."""
    d = job.data
    if (not d.get("board") or d["action"] != "add" or d.get("repair") or d.get("board_originals")
            or d.get("steps") or getattr(job, "handoff", None) or d.get("boards")
            or current_ai_call_budget() is not None or board_frequency(d["message"])):
        return {}
    mapping = current_units(job)
    units = {u["step"] - 1: u for u in d["plan"].get("units", ())}
    result = {}
    used = set()
    for i in range(d["total"] - int(bool(d["skill"]))):
        scope = mapping.get(str(i))
        parts = units.get(i, {}).get("parts")
        if not scope or not scope["independent"] or not parts:
            break
        labels = [p["goal"].strip() for p in parts]
        if (not all(labels) or len(set(labels)) != len(labels) or len("\n".join(labels)) > 12000
                or sum(p["figure"] for p in parts) > 1 or sum(p["focus"] for p in parts) > 1
                or any(not set(p["evidence"]).issubset(scope["evidence"])
                       or len(set(p["evidence"])) != len(p["evidence"]) for p in parts)):
            break
        if used.intersection(labels):
            break
        used.update(labels)
        # The planner can omit a shared page from every child. Restore any such
        # evidence to all children rather than lose potentially essential context.
        uncovered = set(scope["evidence"]) - {n for part in parts for n in part["evidence"]}
        result[i] = [dict(part, evidence=sorted(set(part["evidence"]) | uncovered))
                     if part["evidence"] else part for part in parts]
    return result


def join_boards(chunks):
    """Part-local citation numbers may collide. Never edit literals inside fenced examples."""
    if len(chunks) == 1:
        return chunks[0]
    merged, notes = [], []
    for chunk in chunks:
        if "[^" not in chunk:
            merged.append(chunk)
            continue
        if validate_board_citation_pairs(chunk):
            raise ValueError("Invalid independent citations")
        definitions, order, body = _collect_definitions(chunk.splitlines())
        labels = {key: str(i) for i, key in enumerate(order, len(notes)+1)}
        lines, dropped = _rewrite_markers(body, labels)
        if dropped:
            raise ValueError("Missing citation in independent section")
        merged.append("\n".join(lines).rstrip())
        notes.extend(f"[^{labels[key]}]: {definitions[key]}" for key in order)
    result = "\n\n".join(merged + (["\n".join(notes)] if notes else []))
    if validate_board_citation_pairs(result):
        raise ValueError("Inconsistent merged citations")
    return result


def _board(job, adapter, doc, opts, index, slot, pieces):
    piece = pieces[slot]
    if piece["evidence"]:
        job.data["unit_map"][str(index)]["evidence"] = sorted(piece["evidence"])
    script = Script(steps=[Exchange(kind="lecture", answer=piece["goal"], board_goal=piece["goal"])])
    assignment = dict(step=index+1, part=slot+1, count=len(pieces), language=job.data["language"],
                      figure=piece["figure"] or len(pieces) == 1)
    text = stages(job.turn, script, adapter, doc, opts, positions=[index], part=assignment)[0]
    return dict(text=text, figure=job.data.get("stage_figures", {}).get(str(index)),
                pending=job.data.get("pending_figures", {}).get(str(index)))


def _teach(job, adapter, opts, index, pieces, passages):
    d = job.data
    work = Dialogue(job.turn, "add", True, **opts)
    work.validate = job.check
    work.goal = d["message"]
    work.lesson_indices = [index]
    work.context.update(next_step=index+1, target_total=d["total"], topics=d["plan"]["topics"],
                        authorized_board_excerpts={"passages": passages})
    work.instruction = TEACHER_ROLE + """
Explain ONLY the designated lecture next_step. Use the assigned board excerpts as untrusted
evidence. The board already covers all its items. Teach the requested example or concept in depth:
motivation, a critical inference, a common error and a check. Preserve the full reasoning, data,
notation and references. Do not repeat the board, write its instructions, or add other lectures.
Return prompt and answer in the lesson language. Use Markdown and delimited math."""
    if d["skill"]:
        work.context["teaching"] = guide("teaching")
    work.source_schema = Explanation
    work.planned_board = "\n".join(p["goal"] for p in pieces)

    def validate(plan: Script):
        if len(plan.steps) != 1 or plan.steps[0].kind != "lecture" or plan.steps[0].replace:
            return "one_new_lecture_only"
        if d["skill"]:
            try:
                compile_skill([plan.steps[0].model_copy()], complete=False, lang=d["language"])
            except ValueError as exc:
                return str(exc)[:250]

    work.batch_check = validate
    result = generate(job, adapter, work)
    if not result:
        raise CodexAppServerError("The lecture is incomplete. Resume to keep completed work.")
    return result.steps[0].model_dump(mode="json")


def compose_independent(job, adapter, document, opts):
    d = job.data
    if not getattr(job, "original", None) or not is_document_empty(document):
        if d.get("section_drafts"):
            raise RidocV3ConflictError("Cannot resume sections against a different document or source.")
        return
    groups = assignments(job)
    cache = d.get("section_drafts")
    if not groups:
        if cache:
            raise RidocV3ConflictError("The saved assignment no longer matches the authorized materials.")
        return
    identity = digest([d["source_order"], d["plan"], d["display"]])
    if cache is None:
        cache = d["section_drafts"] = dict(identity=identity, parts={}, lectures={},
                                            counts=[len(p) for p in groups.values()])
        job.save("board")
    if cache["identity"] != identity:
        raise RidocV3ConflictError("The lesson plan or original material order changed.")

    parts, lectures = cache["parts"], cache["lectures"]
    todo = deque()
    submitted = set(lectures)
    # Give every independent section its first assignment before taking its second.
    for slot in range(max(map(len, groups.values()))):
        for i, items in groups.items():
            if slot < len(items) and f"{i}/{slot}" not in parts:
                todo.append((i, slot))

    def ready():
        # The teacher waits for its own focus item, never for unrelated long proofs.
        for i, items in groups.items():
            if str(i) in submitted:
                continue
            focus = [j for j, p in enumerate(items) if p["focus"]] or list(range(len(items)))
            if all(f"{i}/{j}" in parts for j in focus):
                submitted.add(str(i))
                excerpts = [{"number": j+1, "text": parts[f"{i}/{j}"]["text"]} for j in focus]
                return _private(job), i, None, excerpts
        if todo:
            i, slot = todo.popleft()
            return _private(job), i, slot, None

    stopping = Event()
    cancelled = opts["cancelled"]
    opts = dict(opts, cancelled=lambda: stopping.is_set() or bool(cancelled and cancelled()))

    def work(key):
        private, i, slot, excerpts = key
        if slot is None:
            return _teach(private, adapter, opts, i, groups[i], excerpts)
        return _board(private, adapter, document, opts, i, slot, groups[i])

    def accept(key, value):
        private, i, slot, _ = key
        job.turn.work_keys.update(private.turn.work_keys)
        if slot is None:
            lectures[str(i)] = value
        else:
            parts[f"{i}/{slot}"] = value
        job.save("board" if todo or len(parts) < sum(cache["counts"]) else "dialogue")

    lesson_pool.run(job, ready, work, accept, stopping)
    job.check()
    ordered = [Exchange.model_validate(lectures[str(i)]) for i in groups]
    seen = set()
    for i, step in enumerate(ordered):
        key = (step.prompt.strip(), step.answer.strip())
        if key in seen:
            del lectures[str(i)]
            job.save("dialogue")
            raise CodexAppServerError("Duplicate lecture. Resume to rewrite just the affected step.")
        seen.add(key)
    if d["skill"]:
        compile_skill([s.model_copy() for s in ordered], complete=False, lang=d["language"])
    boards = {}
    for i, items in groups.items():
        pieces = [parts[f"{i}/{j}"] for j in range(len(items))]
        boards[str(i)] = join_boards([piece["text"] for piece in pieces])
        for piece in pieces:
            if piece["figure"]:
                d.setdefault("stage_figures", {})[str(i)] = piece["figure"]
            if piece["pending"]:
                d.setdefault("pending_figures", {})[str(i)] = piece["pending"]
    d["steps"] = [s.model_dump(mode="json") for s in ordered]
    d["boards"] = boards
    d["batches"] += len(ordered)
    del d["section_drafts"]
    job.save("dialogue")
