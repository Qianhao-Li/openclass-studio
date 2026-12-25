"""Pi can return complete exchanges directly or delegate independent pieces once."""
from __future__ import annotations

from collections import deque
from threading import Event
from typing import Literal

from pydantic import Field

from openclass_core.models import SourceQueryScope, TurnDecision
from openclass_core.services.codex_app_server import CodexAppServerError
from openclass_core.services.ridoc_v3 import RidocV3ConflictError
from . import lesson_pool
from .arrange import Dialogue, Exchange, Script
from .arrange_intent import authorization, board_allowed, whole_lesson
from .long_plan import targets
from .arrange_store import prepare
from .checkpoints import digest
from .classroom import Chat, INSTRUCTIONS
from .classroom_board import validate_text
from .lesson_jobs import Job
from .lesson_math import normalize_generated_math
from .native_visual import NodeContent
from .workspace import Input, Workspace


class Item(NodeContent):
    kind: Literal["lecture", "followup", "summary"] = "lecture"
    replace: int = Field(default=0, ge=0)
    after: int | None = Field(default=None, ge=0)
    task: str = Field(default="", max_length=8000, description="Optional independent assignment instead of content.")
    evidence: list[int] = Field(default_factory=list, description="1-based relevant original items, empty uses all.")


class Move(Input):
    move: int = Field(ge=1)
    after: int = Field(ge=0, description="Original node number, or 0 for the beginning.")


class Nodes(Input):
    operation: Literal["add", "revise", "mixed", "order"]
    quote: str = Field(min_length=1, max_length=600)
    board_quote: str = Field(default="", max_length=300)
    items: list[Item] = Field(default_factory=list)
    order: Move | list[int] = Field(default_factory=list)


def offer(work):
    turn = work.turn
    if (turn.request.history_branch_action or turn.request.chat_edit_source_commit_id
            or type(turn.context.store).__name__ not in {"RidocWorkspaceStore", "RepositoryRidocAdapter"}):
        return
    graph = turn.archive.package.lessons[turn.context.lesson_id]
    if graph.branches[graph.current_branch].document_cursor_node_id:
        return
    work.tools["nodes"] = (Nodes, "Submit the requested exchanges in final reading order.")
    work.reader = Dialogue(turn, "add", False, activity=work.activity, cancelled=work.cancelled)
    work.context.update(existing_messages=len(work.reader.rows), parallel_limit=lesson_pool.capacity(work))
    for name in ("inspect_lesson", "read_passages", "read_passage", "find_passages"):
        if name in work.reader.tools:
            work.tools[name] = work.reader.tools[name]
    work.instruction += """
Use nodes only for explicit node edits, authored exchanges or a whole lesson. Copy the current directive into quote,
and any explicit instruction to write the board into board_quote. Supply prompt, answer and optional board
markdown together per node, or set task to delegate an independent node with its exact scope, sources and goals.
Use replace for existing message numbers after reading them; after only for insertion. For order give {move, after} or a complete permutation. Never invent student questions. Use exactly the requested count, grouping and sequence."""


class Worker(Workspace):
    assignment_rules = INSTRUCTIONS

    def __init__(self, work, job, item, stopping):
        super().__init__(goal=item.task, target=item.prompt or item.kind, validate=job.check, activity=work.activity,
                         cancelled=lambda: stopping.is_set() or bool(work.cancelled and work.cancelled()))
        self.tools.pop("deliver_candidate")
        self.tools["deliver"] = (NodeContent, "Return this finished node once, including its board increment if requested.")
        self.context.update(instruction=job.data["message"], board=job.data["board"], kind=item.kind)
        self.instruction = "\nComplete only the assigned part. No planning, approval or other steps. Return deliver."

    def execute(self, name, data):
        if name != "deliver":
            return super().execute(name, data)
        if error := _invalid(data, self.context["board"]):
            return {"error": error}
        self.submission = data
        return {"accepted": True}


def _invalid(item, board):
    if not item.answer.strip() or not item.prompt.strip():
        return "A delegated task must supply both a teaching title and its answer."
    if item.markdown and not board:
        return "Board writing was not authorized."
    if item.markdown:
        return validate_text(item.markdown)


def submit(work, data):
    decision = TurnDecision(intent="learning_need", reason="Pi node tool", arrangement=data.operation,
                            arrangement_quote=data.quote, arrangement_board_quote=data.board_quote)
    target = data.items[0].replace if len(data.items) == 1 else None
    action = authorization(work.request, decision, single_target=target)
    if not action:
        return {"error": "Use an explicit instruction for the requested node operation. Use chat otherwise."}
    board = board_allowed(work.request, decision) and work.context["writable"]
    reader = work.reader
    if isinstance(data.order, Move):
        move, anchor = data.order.move, data.order.after
        if action != "order" or max(move, anchor) > len(reader.rows) or move == anchor:
            return {"error": "Use distinct existing node numbers for move and after."}
        order = list(range(1, len(reader.rows) + 1))
        order.remove(move)
        order.insert(order.index(anchor) + 1 if anchor else 0, move)
        data = data.model_copy(update={"order": order})
    reader.action, reader.board = action, board
    if getattr(work.turn, "job", None):
        prior = work.turn.job.data
        if action != prior["action"] or board and not prior["board"]:
            return {"error": "Respect the saved operation and board permissions."}
    expected = targets(work.request.message, action, len(reader.rows))
    replacing = sum(bool(item.replace) for item in data.items)
    actual = (len(data.items) - replacing, replacing)
    if any(count is not None and count != got for count, got in zip(expected, actual)):
        return {"error": "Match the explicit additions and changes.", "counts": expected}
    size = len(work.sources.batch.evidence_items) if work.sources.batch else 0
    for item in data.items:
        if getattr(item, "figure", None) and (not item.markdown or "illustrate" not in work.tools):
            return {"error": "This stage does not allow a figure."}
        if item.task and (item.replace or item.answer or item.markdown or item.kind == "followup"):
            return {"error": "Delegate only independent new nodes. Do not mix a task with its finished content."}
        if any(i < 1 or i > size for i in item.evidence):
            return {"error": "Unknown evidence number."}
        if item.markdown and (not board or validate_text(item.markdown)):
            return {"error": "Use valid board Markdown only where explicitly authorized."}
    script = _script(data, {}, board)
    if error := reader.validate_script(script):
        return {"error": error}
    job = work.turn.job or Job(work.turn, action=action, board=board, skill=whole_lesson(work.request.message),
                               model=digest(work.sources.model.model_dump(mode="json")))
    job.original = work.sources.batch
    scope = work.sources.scope
    job.data.pop("section_drafts", None)
    job.data.update(native=data.model_dump(mode="json"), total=len(data.items), parts={},
                    source_scope=scope.model_dump(mode="json") if scope else None, display=work.sources.display)
    job.save("dialogue")
    return _complete(work, job, data)


def _script(data, parts, board):
    steps = []
    for i, item in enumerate(data.items):
        content = NodeContent.model_validate(parts[str(i)]) if str(i) in parts else item
        steps.append(Exchange(replace=item.replace, after=item.after, kind=item.kind,
                              prompt=content.prompt or item.prompt or item.task[:100],
                              answer=content.answer or item.task or " ",
                              board_goal="write" if content.markdown or (item.task and board) else ""))
    return Script(steps=steps, order=data.order)


def _complete(work, job, data):
    d = job.data
    parts = d["parts"]
    queue = deque(i for i, item in enumerate(data.items) if item.task and str(i) not in parts)
    stopping = Event()

    def produce(i):
        item = data.items[i]
        result = work.sources.run(Worker(work, job, item, stopping), item.evidence)
        if not result:
            raise CodexAppServerError("An independent node was interrupted.")
        return result

    def accept(i, result):
        parts[str(i)] = result.model_dump(mode="json")
        d["batches"] = len(parts)
        job.save("dialogue")

    for i, item in enumerate(data.items):
        if not item.task and str(i) not in parts:
            accept(i, NodeContent(**{key: getattr(item, key) for key in NodeContent.model_fields}))
    if queue:
        lesson_pool.run(job, lambda: queue.popleft() if queue else None, produce, accept, stopping)
    job.check()
    script = _script(data, parts, d["board"])
    work.reader.action, work.reader.board = d["action"], d["board"]
    if error := work.reader.validate_script(script):
        raise CodexAppServerError(error)
    increments = {}
    for i in range(len(data.items)):
        part = NodeContent.model_validate(parts[str(i)])
        if part.markdown:
            increments[i] = normalize_generated_math(part.markdown)
    d.update(steps=[s.model_dump(mode="json") for s in script.steps], boards={str(k): v for k,v in increments.items()})
    job.save("saving")
    work.turn.arrangement = prepare(work.turn, script, increments)
    work.changed = bool(increments)
    work.submission = Chat(reply=work.turn.arrangement.answer)
    return {"accepted": True}


def resume(work, code):
    if "nodes" not in work.tools:
        raise RidocV3ConflictError("This assignment cannot be resumed here.")
    job = Job(work.turn, action="add", board=False, skill=False,
              model=digest(work.sources.model.model_dump(mode="json")), resume=code)
    d = job.data
    scope = SourceQueryScope.model_validate(d["source_scope"]) if d.get("source_scope") else None
    work.request = work.request.model_copy(update={"message": d["message"], "source_query_scope": scope})
    work.sources.request = work.request
    work.sources.scope = scope
    work.sources.display = d.get("display", "")
    work.sources.read(work)
    job.original = work.sources.batch
    work.calls.append("nodes")
    if "native" in d:
        data = Nodes.model_validate(d["native"])
        # A saved edit was validated against this exact branch revision before starting.
        for item in data.items:
            if item.replace:
                from .workspace import Read
                for offset in range(0, len(work.reader.passages[item.replace-1][1]), 3000):
                    work.reader.execute("read_passage", Read(number=item.replace, offset=offset))
        _complete(work, job, data)
        return
    # Prior releases saved separate pieces. Use them as context in the same Pi
    # session, keeping the original operation, account, branch and source bounds.
    work.goal = d["message"]
    work.tools = {name: tool for name, tool in work.tools.items() if name in
                  {"nodes", "calculate", "inspect_lesson", "find_passages", "read_passages", "read_passage"}}
    work.context.update(saved_steps=d["steps"], saved_boards=d["boards"], partial=d.get("section_drafts"))
    work.instruction += " Resume the saved assignment. Reuse complete content unchanged."
    work.sources.run(work)
