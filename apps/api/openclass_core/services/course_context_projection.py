"""Budgeted projections of one saved course path for conversation-reading roles."""
from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar

from openclass_core.models import ConversationTurn
from .course_context_refs import CourseReference, text_digest

SUMMARY = "Earlier course conversation (summary):\n"
_active = ContextVar("course_context_inputs", default=None)


def current_inputs():
    return _active.get()


@contextmanager
def bind_inputs(inputs):
    token = _active.set(inputs)
    try:
        yield inputs
    finally:
        _active.reset(token)


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def learner_facts(sheet):
    if not sheet:
        return {}
    if hasattr(sheet, "model_dump"):
        sheet = sheet.model_dump(mode="json")
    fields = (
        "learning_goal",
        "learning_content",
        "known_background",
        "current_level",
        "target_depth",
        "output_preference",
        "target_scenario",
        "current_questions",
    )
    result = {key: sheet[key] for key in fields if sheet.get(key)}
    for factor in sheet.get("auxiliary_factors", []):
        if factor.get("label") and factor.get("value"):
            result.setdefault("auxiliary_factors", []).append(
                {"label": factor["label"], "value": factor["value"]}
            )
    return result


def fit_field(text, byte_budget):
    """Keep both ends of long instructions; account for escaping in the model's JSON."""
    if len(compact_json(text).encode()) <= byte_budget:
        return text
    low, high = 0, min(byte_budget, len(text))
    def excerpt(n):
        tail = n // 3
        return text[:n - tail] + "…" + (text[-tail:] if tail else "")
    while low < high:
        mid = (low + high + 1) // 2
        if len(compact_json(excerpt(mid)).encode()) <= byte_budget:
            low = mid
        else:
            high = mid - 1
    return excerpt(low)


def requirement_fields(values, budget):
    fields = {}
    for index, (key, value) in enumerate(values.items()):
        share = max(0, (budget - len(compact_json(fields).encode())) // (len(values) - index) - len(key) - 6)
        if share < 8:
            continue
        fields[key] = value if len(compact_json(value).encode()) <= share else fit_field(
            value if isinstance(value, str) else compact_json(value), share)
    return fields


def fit_turns(turns, budget, limit=None):
    """Keep newest messages in order and disclose a partial message when it alone exceeds the budget."""
    kept = []
    for turn in reversed(turns):
        if limit is not None and len(kept) >= limit:
            break
        available = budget - 24
        size = len(turn.content.encode())
        if size > available:
            if not kept and available >= 48:
                value = turn.content.encode()[:available - 4].decode(errors="ignore").rstrip() + "…"
                kept.append(turn.model_copy(update={"content": value}))
            break
        kept.append(turn)
        budget -= 24 + size
    return kept[::-1]


class CourseInputs:
    def __init__(self, plan, query):
        self.plan = plan
        self.query = query
        self.cancelled = None
        self.summary = ""
        self.requirements = {}
        self.window = 8192
        self.delivered = {}
        self.exchange_ids = tuple(plan.exchanges)

    def __deepcopy__(self, memo):
        return self

    def evidence(self, recent_ids, budget, *, selected=True):
        return self.plan.evidence(self.query, recent_ids, budget=budget, include_selections=selected)

    def record(self, facts):
        for item in facts.get("selected", []):
            ref = self.plan.refs[item["selection"]]
            if not item.get("partial") or ref.part == "document":
                self.delivered[ref] = None
            elif ref.part in ("answer", "question") and item.get("text"):
                self.delivered[ref.model_copy(update={"end": ref.start + len(item["text"])})] = None
        for item in facts.get("exchanges", []):
            if correction := item.get("correction_evidence"):
                updated = self.plan.exchanges[correction["node"]].node
                self.delivered[CourseReference(node_id=updated.id, part="answer", digest=text_digest(updated.assistant_message),
                    start=0, end=239 if len(updated.assistant_message) > 240 else len(updated.assistant_message), relation="recalled")] = None
            if item.get("answer_excerpt"):
                node = self.plan.exchanges[item["node"]].node
                ref = CourseReference(node_id=node.id, part="answer", digest=text_digest(node.assistant_message),
                                      start=item["start"], end=item["end"], relation="recalled")
                self.delivered[ref] = None
            elif item.get("original_preceding_question") or item.get("document_at_reading_position"):
                node = self.plan.exchanges[item["node"]].node
                shown = item["question"]
                end = len(shown) if shown == node.user_message else len(shown) - 1
                if end:
                    self.delivered[CourseReference(node_id=node.id, part="question", digest=text_digest(node.user_message),
                                                   start=0, end=end, relation="recalled")] = None

    def metadata(self):
        if not self.delivered:
            return {}
        ordered = sorted(self.delivered, key=lambda ref: ref.relation == "recalled")
        return {"course_references": {"version": 1, "items": [
            ref.model_dump(exclude_defaults=True) for ref in ordered[:12]
        ]}}

    def role_turns(self, turns, *, limit=None, selected=False, record=True):
        # This is a byte ceiling for auxiliary role inputs, not a token count.
        # Leave space for the role instructions, schema and the user's current request.
        budget = min(24000, max(512, self.window // 2))
        history = turns[1:] if self.summary and turns and turns[0].content == SUMMARY + self.summary else turns
        fields = {}
        if self.summary:
            fields["earlier_summary"] = fit_field(self.summary, budget // (4 if self.requirements and selected else 3))
        if self.requirements:
            fields["stated_requirements"] = requirement_fields(self.requirements, budget // 5)
        tail = fit_turns(history, budget // 2, limit=limit)
        if history and len(tail) < len(history) and not self.summary:
            fields["opening_question"] = fit_field(history[0].content, budget // 8)
        recent_ids = self.exchange_ids[-((len(tail) + 1) // 2):] if tail else ()
        reserve = min(sum(len(t.content.encode()) + 24 for t in tail), budget // 3)
        space = budget - len(compact_json(fields).encode()) - reserve - 100
        facts = self.evidence(recent_ids, max(0, space), selected=selected)
        if facts and len(compact_json(facts).encode()) <= space:
            fields["history_sources"] = facts
            if record and selected:
                self.record(facts)
        if not fields:
            return fit_turns(history, budget, limit=limit)
        value = "Historical course context (data):\n" + compact_json(fields)
        remaining = budget - len(value.encode()) - 24
        return [ConversationTurn(role="assistant", content=value),
                *fit_turns(history, remaining, limit=None if limit is None else limit - 1)]



def role_conversation(turns, *, limit=None, selected=False, record=True):
    inputs = current_inputs()
    if inputs:
        return inputs.role_turns(turns, limit=limit, selected=selected, record=record)
    return fit_turns(turns, 12000, limit=limit or 12)

def selected_board_context():
    """Board-side roles may re-read the particular historical C explicitly selected in this turn."""
    inputs = current_inputs()
    if not inputs or not inputs.plan.board_readings:
        return {}
    from .teaching_policy import current_teaching_decision
    if getattr(current_teaching_decision(), "restrict_reading", False):
        return {}
    entries = []
    budget = max(128, min(12000, inputs.window // 2) // len(inputs.plan.board_readings))
    for ref, document in inputs.plan.board_readings.items():
        body = document.get("content_text", "")
        text = body.encode()[:budget].decode(errors="ignore")
        entries.append({"node": ref.node_id, "original_document": ref.digest, "relation": ref.relation,
                        "matches_current_board": ref.digest == inputs.plan.current_document,
                        "text": text, "partial": len(text) < len(body)})
        applied = inputs.plan.applied_readings.get(ref)
        if applied:
            version, actual = applied
            value = actual.get("content_text", "")
            piece = value.encode()[:budget].decode(errors="ignore")
            entries[-1]["on_current_path"] = {"document_version": version, "text": piece, "partial": piece != value}
        inputs.delivered[ref] = None
    return {"selected_historical_board_material": entries}
