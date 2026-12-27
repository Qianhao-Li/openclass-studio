"""Request-scoped, non-persistent previews for one verified text replacement."""
from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar

from pydantic_core import from_json

from .passage_execution import plain_text

_output = ContextVar("passage_events", default=None)
_draft = ContextVar("passage_draft", default=None)
_LOG = logging.getLogger(__name__)
_MARKUP = re.compile(r'[\x00-\x08<>$\x60\\\[\]{}]|!\(|\*\*|__|(?:^|\n)\s*(?:#|[-+*] |\d+[.)] |\|)')
_END = re.compile(r'[。！？!?]|\.(?=\s)|\n\n')


@contextmanager
def passage_events(sink):
    token = _output.set(sink)
    try:
        yield
    finally:
        _output.reset(token)


@contextmanager
def capture_operation(stream):
    token = _draft.set(stream)
    try:
        yield
    finally:
        _draft.reset(token)


def operation_options(schema):
    stream = _draft.get()
    if stream is None:
        return {}
    from .mutation_planner import MutationPlannerModelDraft
    return {"on_text_delta": stream.feed} if schema is MutationPlannerModelDraft else {}


class PassagePreview:
    """Expose plain text only. A preview conveys neither a commit nor a write capability."""

    @classmethod
    def for_task(cls, lesson, task, allowed, cancelled):
        if not allowed or _output.get() is None or task.source_query_scope:
            return None
        focus = task.target_location
        if (not focus or focus.kind != "paragraph" or task.content_extent != "paragraph"
                or task.requested_action != "edit" or task.document_destination != "current_lesson"
                or focus.document_id != lesson.board_document.id or focus.lesson_id != lesson.id
                or len(focus.source_segment_ids) != 1 or task.location_kind == "insertion_anchor"):
            return None
        from openclass_core.services.board_segment_index import build_board_segment_index
        matches = [s for s in build_board_segment_index(lesson.board_document).segments
                   if s.segment_id == focus.segment_id and s.text_hash == focus.text_hash and len(s.node_path) == 1]
        if len(matches) != 1:
            return None
        index = matches[0].node_path[0]
        original = plain_text(lesson.board_document.content_json["content"][index])
        if not original or original != focus.excerpt.strip():
            return None
        return cls(_output.get(), focus, index, original, cancelled)

    def __init__(self, sink, focus, index, original, cancelled):
        self.sink, self.cancelled = sink, cancelled
        self.focus = focus
        self.base = {"document_id": focus.document_id, "index": index, "original": original}
        self.raw, self.last = "", []
        self.invalid = False

    def _send(self, paragraphs):
        if self.last == paragraphs or (self.cancelled and self.cancelled()):
            return
        try:
            self.sink({**self.base, "paragraphs": paragraphs, "persisted": False})
            self.last = paragraphs
        except Exception:
            _LOG.warning("Temporary passage preview unavailable", exc_info=True)

    def reset(self):
        self.raw, self.invalid = "", False
        self._send([])

    def reject(self):
        self.reset()
        self.invalid = True

    def feed(self, delta):
        if not delta or self.invalid:
            return
        if len(self.raw) + len(delta) > 65536:
            self.reject()
            return
        self.raw += delta
        if not any(c in delta for c in '。！？!?."\\\n}'):
            return
        try:
            payload = self.raw.lstrip()
            if payload.startswith(("\x60\x60\x60json\n", "\x60\x60\x60\n")):
                payload = payload.partition("\n")[2]
            obj = from_json(payload, allow_partial="trailing-strings")
        except (ValueError, TypeError):
            return
        operations = obj.get("operations") if isinstance(obj, dict) else None
        if not isinstance(operations, list) or not operations:
            return
        op = operations[0]
        if not isinstance(op, dict):
            return
        if len(operations) != 1:
            self.reject()
            return
        value = op.get("content_markdown")
        if not isinstance(value, str) or len(value) > 16000 or _MARKUP.search(value):
            return
        # Only prose may be incomplete. Read identities from completed JSON
        # tokens so a transport split halfway through an ID cannot reject it.
        try:
            complete = from_json(payload, allow_partial=True)
            stable = complete["operations"][0]
        except (ValueError, IndexError, KeyError, TypeError):
            return
        if (complete.get("extent","paragraph") != "paragraph"
                or complete.get("destination","current_lesson") != "current_lesson"):
            self.reject()
            return
        binding = stable.get("binding")
        if (stable.get("action") != "edit" or not isinstance(binding, dict)
                or binding.get("kind") != "target_range" or binding.get("position") != "replace"):
            return
        for key in ("lesson_id", "document_id", "segment_id", "text_hash", "excerpt_hash"):
            if binding.get(key) and binding[key] != getattr(self.focus, key):
                self.reject()
                return
        # Never send incomplete structured data, planner notes or the next unfinished sentence.
        ends = list(_END.finditer(value))
        if not ends:
            return
        paragraphs = [x.strip() for x in re.split(r"\n\s*\n", value[:ends[-1].end()]) if x.strip()]
        if paragraphs:
            self._send(paragraphs)

    def ready(self, document, positions):
        if positions and sorted(positions) == list(range(self.base["index"], self.base["index"]+len(positions))):
            text = [plain_text(document.content_json["content"][i]) for i in sorted(positions)]
            if all(text) and sum(map(len, text)) <= 16000:
                self._send(text)
                return
        self.reject()


class TeachingStream:
    """Publish complete sentences from the approved teacher and send any remaining suffix once."""

    def __init__(self, callback, cancelled):
        self.callback, self.cancelled = callback, cancelled
        self.buffer = self.sent = ""

    def feed(self, text):
        if not self.callback or not text or (self.cancelled and self.cancelled()):
            return
        self.buffer += text
        if not self.sent:
            self.buffer = self.buffer.lstrip()
        stops = list(_END.finditer(self.buffer))
        if not stops:
            return
        end = stops[-1].end()
        fragment = self.buffer[:end].rstrip()
        if not fragment:
            return
        self.callback(fragment)
        self.sent += fragment
        self.buffer = self.buffer[len(fragment):]

    def finish(self, answer):
        if self.callback and not (self.cancelled and self.cancelled()) and answer.startswith(self.sent):
            suffix = answer[len(self.sent):]
            if suffix:
                self.callback(suffix)
