"""A capability over a frozen reading scope and *one* temporary writing fragment.

The board tree, user identity, credentials and commit operations stay in the caller.
"""
from __future__ import annotations

import ast
from collections import Counter
from difflib import unified_diff
from fractions import Fraction
import hashlib
import json
import operator
import re
from threading import RLock
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from openclass_core.models import AgentActivityEvent
from openclass_core.services.codex_app_server import CodexTurnCancelledError
from openclass_core.services.rich_document import build_document, looks_like_html_content
from .budget import tool_calls


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Browse(Input):
    start: int = Field(default=1, ge=1)


class Search(Input):
    query: str = Field(min_length=1, max_length=200)
    start: int = Field(default=1, ge=1)


class Read(Input):
    number: int = Field(ge=1)
    offset: int = Field(ge=0, default=0)


class Calculate(Input):
    expression: str = Field(min_length=1, max_length=160)


class Patch(Input):
    version: int = Field(ge=0)
    before: str = Field(min_length=1, max_length=16000)
    after: str = Field(max_length=24000)


class Submit(Input):
    version: int = Field(ge=0)
    passages: list[int] = Field(default_factory=list, max_length=5)
    related_findings: str = Field(default="", max_length=850)
    unresolved: str = Field(default="", max_length=500)


def evaluate(expression):
    # Arithmetic only, with bounded exact intermediate values. Never execute model code.
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
    tree = ast.parse(expression, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 80:
        raise ValueError

    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            raw = ast.get_source_segment(expression, node)
            if not re.fullmatch(r"[0-9]{1,24}(?:\.[0-9]{1,16})?", raw):
                raise ValueError
            return Fraction(raw)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return (-1 if isinstance(node.op, ast.USub) else 1) * visit(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            return ops[type(node.op)](visit(node.left), visit(node.right))
        raise ValueError

    return str(visit(tree.body))


def protected(text):
    # The agent cannot manufacture citations, change component programs, or move an asset.
    return re.findall(r"(?ms)^\x60{3,}[^\n]*\n.*?^\x60{3,}[ \t]*$|^\[\^[^\]]+\]:[^\n]*"
                      r"|\[\^[^\]\n]+\]|\[\[OPENCLASS[^\n]*?\]\]|!\[[^\n]*?\]\([^)\n]*\)", text)


def inspect_text(text):
    from openclass_core.services.board_browser_review import inspect_board, BoardBrowserUnavailable
    try:
        document = build_document(title="", content_text=text, normalize_citations=False)
        result = inspect_board(document, responsive=True)
    except (BoardBrowserUnavailable, OSError, ValueError):
        return {"render": "unavailable"}
    return {
        "render": "measured",
        "formula_errors": [{"block": item.get("block"), "message": str(item["error"])[:200]}
                           for item in result.get("math", []) if item.get("error")][:10],
        "layout": [{"width": view.get("width"), "issues": view.get("issues", [])[:8]}
                   for view in result.get("viewports", [])],
    }


class Workspace:
    def __init__(self, *, goal, target, draft=None, passages=(), originals=(), validate=None, cancelled=None,
                 activity=None, validate_patch=None):
        self.goal, self.target = goal, target
        self.base = self.text = draft
        self.passages, self.originals = tuple(passages), tuple(originals)
        self.validate, self.cancelled, self.activity = validate, cancelled, activity
        self.validate_patch = validate_patch
        self.lock = RLock()
        self.turn_id = "teaching-" + uuid4().hex
        self.version = 0
        self.calls = []
        self.read = {}
        self.submission = None
        self.checked = {}
        self.stalled = False
        self.seen = Counter()
        self.tools = {
            "calculate": (Calculate, "Check exact arithmetic with decimal numbers, parentheses and + - * /."),
            "deliver_candidate": (Submit, "Propose this version. Cite only actually read passage numbers. No saving."),
        }
        if self.passages:
            self.tools.update({
                "inspect_lesson": (Browse, "Browse numbered saved passages in reading order; follow next_start."),
                "find_passages": (Search, "Search this authorized lesson for a literal term or symbol."),
                "read_passage": (Read, "Read one saved passage using its number. Follow next_offset as needed."),
            })
        if self.originals:
            self.tools.update({
                "find_sources": (Browse, "List the authorized original text units delivered to this writer."),
                "read_source": (Read, "Reopen a delivered original text unit. Do not cite by this internal number."),
            })
        if draft is not None:
            self.tools.update({
                "inspect_draft": (Browse, "Inspect draft from 1-based character start and see changes from initial draft."),
                "apply_patch": (Patch, "Replace an exact unique excerpt in the current draft, preserving citations and resources."),
                "check_draft": (Input, "Measure the current draft's formula rendering and layout in an offline browser."),
            })

    def guard(self):
        if self.cancelled and self.cancelled():
            raise CodexTurnCancelledError("Teaching task cancelled")
        if self.validate:
            self.validate()

    def definitions(self):
        return [{"name": k, "label": k, "description": desc, "parameters": schema.model_json_schema()}
                for k, (schema, desc) in self.tools.items()]

    def emit(self, name):
        if self.activity:
            self.activity(AgentActivityEvent(
                turn_id=self.turn_id, stage="execute_role", role="BoardEditor" if self.base is not None else "BoardManager",
                label=name, metadata={"kind": "teaching_tool", "tool": name, "draft_version": self.version,
                                      "step": len(self.calls)}))

    def act(self, name, args):
        with self.lock:
            self.guard()
            if name not in self.tools:
                return {"error": "unavailable_tool"}
            if self.submission or self.stalled or len(self.calls) >= tool_calls():
                return {"error": "task_closed"}
            self.calls.append(name)
            try:
                data = self.tools[name][0].model_validate(args)
            except ValidationError:
                return {"error": "invalid_arguments", "expected": self.tools[name][0].model_json_schema()}
            key = hashlib.sha256(json.dumps([self.version, name, args], sort_keys=True).encode()).digest()
            self.seen[key] += 1
            if self.seen[key] > 2:
                self.stalled = True
                return {"error": "no_progress"}
            result = self.execute(name, data)
            self.guard()
            self.emit(name)
            return {"version": self.version, **result}

    def execute(self, name, data):
        if name in ("inspect_lesson", "find_passages", "find_sources"):
            rows = self.originals if name == "find_sources" else self.passages
            query = getattr(data, "query", "").casefold()
            hits = []
            for i in range(data.start - 1, len(rows)):
                heading, body = rows[i]
                if query and query not in (heading + "\n" + body).casefold():
                    continue
                if len(hits) == 16:
                    return {"results": hits, "next_start": i + 1}
                hits.append({"number": i + 1, "heading": heading[:180], "opening": body[:100]})
            return {"results": hits}

        if name in ("read_passage", "read_source"):
            rows = self.passages if name == "read_passage" else self.originals
            if data.number > len(rows):
                return {"error": "unknown_position"}
            heading, body = rows[data.number - 1]
            if data.offset >= len(body):
                return {"error": "offset_out_of_range"}
            end = data.offset + 3000
            item = {"number": data.number, "heading": heading[:250], "text": body[data.offset:end],
                    "offset": data.offset, "next_offset": end if end < len(body) else None}
            if name == "read_passage":
                self.read[data.number] = item
            return item

        if name == "calculate":
            try:
                return {"result": evaluate(data.expression)}
            except (SyntaxError, ValueError, ArithmeticError, RecursionError):
                return {"error": "invalid_arithmetic"}

        if name == "inspect_draft":
            start = data.start - 1
            diff = unified_diff(self.base.splitlines(), self.text.splitlines(), n=1, lineterm="")
            return {"text": self.text[start:start+8000], "length": len(self.text),
                    "diff": "\n".join(diff)[:3000] if self.version else ""}

        if name == "check_draft":
            if self.version not in self.checked:
                self.checked[self.version] = inspect_text(self.text)
            return self.checked[self.version]

        if data.version != self.version:
            return {"error": "stale_draft"}
        if name == "apply_patch":
            if self.text.count(data.before) != 1:
                return {"error": "ambiguous_or_missing", "hint": "Read again and include adjacent text."}
            updated = self.text.replace(data.before, data.after, 1)
            if not updated.strip() or updated == self.text:
                return {"error": "no_change_or_empty"}
            if (len(updated) > len(self.base) + 24000 or looks_like_html_content(data.after)
                    or protected(updated) != protected(self.base)
                    or updated.count(chr(96)*3) != self.base.count(chr(96)*3)):
                return {"error": "protected_content_or_format"}
            if self.validate_patch:
                problem = self.validate_patch(updated)
                if problem:
                    return {"error": problem}
            self.version += 1
            self.text = updated
            return {"changed": True, "length": len(updated), "recheck": True}

        if any(i not in self.read for i in data.passages):
            return {"error": "unread_passage"}
        if self.passages and not self.read:
            return {"error": "read_relevant_evidence_first"}
        if data.related_findings and not data.passages:
            return {"error": "cite_read_passages"}
        self.submission = data
        return {"candidate_received": True}
