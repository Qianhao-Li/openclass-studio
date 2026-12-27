"""Build teaching context from the saved reading path and its document occurrences.

The plan borrows the verified archive for this turn. It has no storage or model
permissions. Reads outside the effective path require a selection on this request.
"""
from __future__ import annotations

import json
import re
from .course_memory import attribution, rank
from dataclasses import dataclass

from .course_context_blocks import BoardBlocks
from .course_context_refs import resolve_reference, saved_references, selected_references
from .ridoc_learning_sequence import branch_at, branch_sequence, conversation_prefix, sequence_at_node
from .ridoc_v3 import RidocDocumentNode, RidocMessageNode


def bounded_text(text, maximum):
    if len(text) <= maximum:
        return text
    return text[:max(0, maximum - 1)] + "…"


def search_terms(text):
    # Bigrams also match a technical name inside an unsegmented Japanese/Chinese query.
    terms = set()
    for token in re.findall(r"[\u3040-\u30ff\u3400-\u9fff]+|[^\W_]+", text.casefold()):
        if "\u3040" <= token[0] <= "\u9fff":
            terms.update(token[n:n + 2] for n in range(len(token) - 1))
            if len(token) == 1:
                terms.add(token)
        else:
            terms.add(token)
    return terms


@dataclass(frozen=True)
class Exchange:
    node: RidocMessageNode
    previous: str | None
    original_previous: str | None
    position_document: str
    author: str = "unknown"

    @property
    def moved(self):
        return self.original_previous != self.previous


def document_ref_at(archive, branch, node, previous):
    occurrence = branch.document_occurrences.get(node.id)
    if occurrence:
        return archive.document_states[occurrence.after_state_ref].document_ref
    if node.id in branch.replay_document_refs:
        return branch.replay_document_refs[node.id]
    if isinstance(node, RidocDocumentNode):
        return node.after_document_ref
    if isinstance(node, RidocMessageNode):
        return previous or node.document_ref
    return getattr(node, "document_ref", previous)


class ContextPlan:
    def __init__(self, archive, lesson_id, request, parent=None, *, actor=None):
        self.actor = actor
        self.lesson_id = lesson_id
        self.revision = archive.revision.value if archive.revision else ""
        self.branch = branch_at(archive, lesson_id, parent)
        graph = archive.package.lessons[lesson_id]
        action = request.history_branch_action
        if action and action.expected_branch and action.expected_branch != graph.current_branch:
            from .ridoc_v3 import RidocV3ConflictError
            raise RidocV3ConflictError("The selected learning path changed. Reopen the intended branch.")
        branch = graph.branches[self.branch]
        sequence = branch_sequence(archive, lesson_id, self.branch)
        if parent:
            sequence = (sequence[:sequence.index(parent) + 1] if parent in sequence else
                        sequence_at_node(archive, lesson_id, parent))
        if parent and request.history_branch_action:
            action = request.history_branch_action
            self.branch, sequence = conversation_prefix(archive, lesson_id, action.source_node_id, action.kind, parent)
            branch = graph.branches[self.branch]
        from .learner.plan_scope import plan_slot
        self.review_slot = None if request.history_branch_action else plan_slot(lesson_id, graph, self.branch)
        self.scope_end = sequence[-1] if sequence else None
        self.sequence = tuple(sequence)
        self.nodes = {identity: archive.nodes[f"{lesson_id}/{identity}"] for identity in sequence}
        self._rank_cache = {}
        self.refs = selected_references(archive, lesson_id, request)
        self.selected = {ref: resolve_reference(ref, archive.nodes[f"{lesson_id}/{ref.node_id}"])
                         for ref in self.refs}
        self.selected_authors = {r: attribution(archive.nodes[f"{lesson_id}/{r.node_id}"], actor) for r in self.refs}
        self.board_readings = {
            ref: archive.documents[ref.digest] for ref in self.refs if ref.part == "document"
        }
        self.exchanges = {}
        self.current_document = ""
        self.current_change = None
        self.applied_readings = {}
        doc_refs = {ref.node_id: ref for ref in self.board_readings}
        current_ref = ""
        previous = None
        def original_question(node):
            def is_message(key):
                record = archive.node_refs.get(f"{lesson_id}/{key}")
                if record is not None:
                    return record.kind == "M"
                return isinstance(archive.nodes.get(f"{lesson_id}/{key}"), RidocMessageNode)
            if node.learning_context_node_ids:
                return next((key for key in reversed(node.learning_context_node_ids) if is_message(key)), None)
            # An older course may only identify the original parent. Follow a single
            # document chain; a merge with two parents has no unique preceding question.
            parents = node.parent_ids
            seen = set()
            while len(parents) == 1 and parents[0] not in seen:
                key = parents[0]
                if is_message(key):
                    return key
                seen.add(key)
                parent_node = archive.nodes.get(f"{lesson_id}/{key}")
                parents = parent_node.parent_ids if parent_node else []
            return None

        for identity, node in self.nodes.items():
            current_ref = document_ref_at(archive, branch, node, current_ref)
            selected_doc = doc_refs.get(identity)
            if selected_doc and current_ref != selected_doc.digest:
                self.applied_readings[selected_doc] = (current_ref, archive.documents[current_ref])
            if isinstance(node, RidocMessageNode):
                original = original_question(node)
                self.exchanges[identity] = Exchange(node, previous, original, current_ref, attribution(node, actor))
                previous = identity
            else:
                self.current_change = identity
            if identity == branch.document_cursor_node_id and not parent:
                self.current_document = current_ref
        if branch.current_state_ref and (not parent or (sequence == branch.learning_node_ids and not branch.document_cursor_node_id)):
            self.current_document = archive.document_states[branch.current_state_ref].document_ref
            occurrence = branch.document_occurrences.get(self.current_change)
            if occurrence and occurrence.after_state_ref != branch.current_state_ref:
                self.current_change = None
        self.current_document = self.current_document or current_ref
        if not parent and branch.document_cursor_node_id in self.nodes:
            self.current_change = branch.document_cursor_node_id
        occurrence = branch.document_occurrences.get(self.current_change)
        state = archive.document_states.get(branch.current_state_ref)
        if state is None or state.document_ref != self.current_document:
            state = archive.document_states.get(occurrence.after_state_ref) if occurrence else None
        self.blocks = BoardBlocks(archive.documents, archive.document_states, self.current_document, state)
        from .course_dependencies import review_impacts
        self.review = review_impacts(self.nodes, self.current_document)
        self.replacements = {}
        for ex in self.exchanges.values():
            for ref in saved_references(ex.node):
                if ref.relation == "replaces" and resolve_reference(ref, self.nodes.get(ref.node_id)) is not None:
                    self.replacements.setdefault(ref.node_id, []).append(
                        {"by": ex.node.id, "part": ref.part, "start": ref.start, "end": ref.end})
        self.has_inherited = any(ex.author != "self" for ex in self.exchanges.values())
        self.origin_branches = {ex.node.branch_name for ex in self.exchanges.values()}

    def historical_document(self, archive):
        from ..models import BoardDocument
        return BoardDocument.model_validate(archive.documents[self.current_document]).model_copy(deep=True)

    def bind_selections(self, request):
        """Use server material for whole-node selections. Plain user-selected text is still user input."""
        by_id = {ref.node_id: ref for ref in self.refs if ref.part in ("exchange", "document")}
        def canonical(selection):
            if selection is None or selection.kind != "chat" or selection.source_commit_id:
                return selection
            ref = by_id.get(selection.segment_id)
            if ref is None:
                return selection
            text = ("Selected historical board version " + ref.digest if ref.part == "document" else
                    bounded_text(self.selected[ref], 12000))
            return selection.model_copy(update={"excerpt": text, "before_text": "", "after_text": "",
                                               "heading_path": []})
        request.selection = canonical(request.selection)
        request.selections = [canonical(selection) for selection in request.selections]

    def __deepcopy__(self, memo):
        # A plan belongs to one verified request revision. model_copy(deep=True)
        # in routing must not duplicate a book's nodes or change its membership.
        return self

    def origin(self, identity):
        ex = self.exchanges[identity]
        result = {"node": identity, "branch": ex.node.branch_name, "question_author": ex.author}
        if ex.node.assistant_source == "manual":
            result["answer_author"] = ex.author
        if identity in self.review:
            result["requires_review"] = self.review[identity]
        if identity in self.replacements:
            result["explicitly_replaced_by"] = self.replacements[identity][-4:]
        if ex.moved:
            if ex.original_previous in self.exchanges:
                old = self.exchanges[ex.original_previous].node
                result["original_preceding_question"] = {"node": old.id, "speaker": self.exchanges[old.id].author, "question": bounded_text(old.user_message, 160),
                                                       "answer_excerpt": bounded_text(old.assistant_message, 240)}
            else:
                result["original_preceding_question"] = "unavailable" if ex.original_previous else "none"
            result["reading_predecessor"] = ex.previous
        if ex.node.document_ref != ex.position_document:
            result["document_at_answer"] = ex.node.document_ref
            result["document_at_reading_position"] = ex.position_document
        refs = saved_references(ex.node)
        if refs:
            result["cited_modules"] = [
                {"node": r.node_id, "part": r.part, "relation": r.relation, "version": r.digest,
                 "start": r.start, "end": r.end,
                 "available": resolve_reference(r, self.nodes.get(r.node_id)) is not None}
                for r in refs
            ]
        return result

    def needs_origin(self, identity):
        ex = self.exchanges[identity]
        return (identity in self.review or identity in self.replacements or ex.moved or ex.node.document_ref != ex.position_document or
                len(self.origin_branches) > 1 or bool(saved_references(ex.node)))

    def rank(self, query, candidates):
        key = (query, tuple(candidates))
        if key in self._rank_cache:
            return self._rank_cache[key]
        ranked = rank(self, query, candidates, search_terms)
        self._rank_cache[key] = ranked
        return ranked

    def evidence(self, query, recent_ids, *, budget, include_selections=True):
        """Select exact, branch-authorized history for this call. No board body or source grants."""
        recent = set(recent_ids)
        older = [identity for identity in self.exchanges if identity not in recent]
        refs = []
        for index, (ref, value) in enumerate(self.selected.items() if include_selections else ()):
            item = {"selection": index, "node": ref.node_id, "part": ref.part, "relation": ref.relation,
                    "version": ref.digest, "on_path": ref.node_id in self.nodes}
            if ref.part == "document":
                item["document_version"] = ref.digest
            elif value:
                item["text"] = value
                item["speaker"] = self.selected_authors[ref]
            refs.append(item)
        ranked = self.rank(query, older)[:3] if older else []
        latest_by_branch = {}
        if len(self.origin_branches) > 1:
            for identity, ex in self.exchanges.items():
                latest_by_branch[ex.node.branch_name] = identity
        affected = [k for k in reversed(self.exchanges) if k in self.review]
        relevant = dict.fromkeys([*(r.node_id for r in self.refs if include_selections), *ranked, *affected[:3], *latest_by_branch.values(), *reversed(tuple(recent_ids))])
        notes = []
        for identity in relevant:
            if identity not in self.exchanges:
                continue
            ex = self.exchanges[identity]
            if identity not in ranked and not self.needs_origin(identity) and ex.node.document_ref == self.current_document:
                continue
            note = self.origin(identity)
            note["question"] = bounded_text(ex.node.user_message, 240)
            by = self.review.get(identity, {}).get("correction")
            if not by and identity in self.replacements:
                by = self.replacements[identity][-1]["by"]
            if by and by in self.exchanges:
                updated = self.exchanges[by]
                note["correction_evidence"] = {"node": by, "speaker": updated.author,
                    "question": bounded_text(updated.node.user_message, 160),
                    "reply": bounded_text(updated.node.assistant_message, 240)}
            citations = []
            for ref in saved_references(ex.node):
                if ref.relation == "recalled":
                    continue
                passage = resolve_reference(ref, self.nodes.get(ref.node_id))
                if passage:
                    citations.append({"node": ref.node_id, "relation": ref.relation,
                                      "speaker": self.exchanges[ref.node_id].author,
                                      "excerpt": bounded_text(passage, 320)})
            if citations:
                note["cited_passages"] = citations[:3]
            if identity in ranked:
                start, end = self.excerpt_range(ex.node.assistant_message, query)
                note.update(answer_excerpt=ex.node.assistant_message[start:end], start=start, end=end)
            if ex.node.document_ref != self.current_document:
                note["answered_on_earlier_board"] = True
            targets = self.blocks.targets(ex.node)
            if targets:
                note["board_targets"] = targets
            notes.append(note)
            if len(notes) == 12:
                break
        if not (refs or notes):
            return {}
        facts = {"branch": self.branch, "current_document": self.current_document,
                 "current_document_node": self.current_change, "selected": [], "exchanges": [], "selected_count": len(refs)}
        # Bound serialized bytes, including escaped non-ASCII data. Selected references
        # have priority. Preserve identity when only part of the selected text fits.
        def size(obj):
            return len(json.dumps(obj, ensure_ascii=False).encode())
        for field, values in (("selected", refs), ("exchanges", notes)):
            for value in values:
                available = budget - size(facts) - 32
                if "text" in value:
                    meta = {k: v for k, v in value.items() if k != "text"}
                    limit = max(0, available - size(meta) - 24)
                    body = value["text"]
                    excerpt = body.encode()[:min(12000, max(0, limit - 40))].decode(errors="ignore")
                    value = {**meta, "text": excerpt, "partial": len(excerpt) < len(body)}
                if size(value) > available and "requires_review" in value:
                    value = {k: v for k, v in value.items() if k in (
                        "node", "question", "question_author", "requires_review", "correction_evidence")}
                if size(value) > available:
                    continue
                facts[field].append(value)
        if (refs or facts["exchanges"]) and size(facts) <= budget:
            return facts
        return {"omitted_selections": len(refs)} if refs and budget >= 40 else {}

    @staticmethod
    def excerpt_range(text, query):
        terms = sorted(search_terms(query), key=lambda term: (-len(term), term))
        match = next((found for term in terms if (found := re.search(re.escape(term), text, re.IGNORECASE))), None)
        at = match.start() if match else 0
        start = max(0, at - 110)
        return start, min(len(text), start + 600)
