"""Plan a lesson in memory. Publish the complete branch in one existing RIDOC mutation."""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass

from openclass_core.models import BoardDocument, now_iso
from openclass_core.services.board_change_review import BoardValidationError, review_board_change
from openclass_core.services.rich_document import (
    build_document,
    document_changed,
    is_document_empty,
    rebuild_document_from_content_json,
)
from openclass_core.services.ridoc_document_actions import build_document_action
from openclass_core.services.ridoc_learning_sequence import branch_replay, branch_sequence, set_branch_sequence
from openclass_core.services.ridoc_v3 import (
    RidocBranch,
    RidocDocumentNode,
    RidocMessageNode,
    RidocV3ConflictError,
    RidocV3Error,
    store_document,
)
from openclass_core.services.ridoc_v34_states import capture_node, state_result, upgrade_archive
from openclass_core.services.ridoc_workspace_store import _inherit_history_state

from .arrange import authored
from .checkpoints import current, digest


@dataclass
class Prepared:
    candidate: object
    transaction: str
    answer: str


def _footnotes(nodes):
    for node in nodes:
        if node.get("type") in {"citationRef", "citationReference"}:
            yield node["attrs"]
        yield from _footnotes(node.get("content", ()))


def _with_fresh_labels(nodes, preceding):
    """Labels are local to each generated fragment. Keep pre-existing anchors intact."""
    from openclass_core.services.board_citations import citation_anchor_id

    result = deepcopy(nodes)
    notes = list(_footnotes(result))
    if not notes:
        return result
    used = {str(attrs["label"]) for attrs in _footnotes(preceding)}
    mapping = {}
    label = 1
    for attrs in notes:
        old = attrs["label"]
        if old not in mapping:
            while str(label) in used:
                label += 1
            mapping[old] = str(label)
            label += 1
        current = mapping[old]
        attrs.update(label=current, anchorId=citation_anchor_id(current))
    return result


def _append_stage(blocks, fragment):
    new = _with_fresh_labels(fragment.content_json["content"], blocks)
    # The existing board is immutable. Gather only new definitions after the new body.
    blocks.extend(new)
    blocks.sort(key=lambda block: block.get("type") == "citationReference")


def _extend(base, blocks):
    if not blocks:
        return base
    tree = deepcopy(base.content_json)
    if is_document_empty(base):
        tree["content"] = []
    content = tree.setdefault("content", [])
    content.extend(_with_fresh_labels(blocks, content))
    return rebuild_document_from_content_json(base, tree)


def schedule(archive, lid, script):
    """Use the same sequence of retained and edited events for review and commit."""
    original = branch_sequence(archive, lid)
    nodes = [archive.nodes[f"{lid}/{k}"] for k in original]
    return original, list(_schedule(nodes, script))


def _schedule(nodes, script):
    # Existing C actions stay at their original reading position. Never move an
    # exchange across different board states under a text-only authorization.
    messages = [n for n in nodes if isinstance(n, RidocMessageNode)]
    indices = {n.id: i for i, n in enumerate(messages, 1)}
    replacements = {}
    additions = defaultdict(list)
    for i, step in enumerate(script.steps):
        if step.replace:
            replacements[step.replace] = i
        else:
            additions[step.after].append(i)
    number = 0
    for pos, node in enumerate(nodes):
        if isinstance(node, RidocMessageNode):
            number = indices[node.id]
            if number == 1:
                for i in additions[0]:
                    yield None, i
            source = messages[script.order[number - 1] - 1] if script.order else node
            if source.document_ref != node.document_ref:
                raise RidocV3Error("Reorder questions within the same board stage.")
            yield source, replacements.get(number)
        else:
            if not isinstance(node, RidocDocumentNode):
                raise RidocV3Error("This course contains a legacy merge. Use a new branch.")
            yield node, None
        if pos + 1 == len(nodes) or isinstance(nodes[pos + 1], RidocMessageNode):
            if not messages and pos + 1 == len(nodes):
                for i in additions[0]:
                    yield None, i
            if number:
                for i in additions[number]:
                    yield None, i
    for i in additions[None]:
        yield None, i


def _fork(store, owner, archive, graph, ids, token):
    old = graph.branches[graph.current_branch]
    name = "arrange-" + token[:10]
    if name in graph.branches:
        raise RidocV3ConflictError("The lesson branch already exists.")
    branch = RidocBranch(
        name=name,
        base_node_id=ids[-1],
        head_node_id=ids[-1],
        creation_order=max(
            [len(graph.branches) - 1, *(b.creation_order or 0 for b in graph.branches.values())]
        )
        + 1,
    )
    _inherit_history_state(branch, old, ids)
    graph.branches[name] = branch
    graph.current_branch = name
    if hasattr(store, "_record_branch"):
        store._record_branch(archive, graph, branch, owner)
    set_branch_sequence(archive, graph.id, name, ids)
    return branch


def prepare(turn, script, increments):
    c = turn.context
    store, owner, lid = c.store, c.owner_user_id, c.lesson_id
    tx = turn.request.turn_id
    if hasattr(store, "_actor_transaction"):
        tx = store._actor_transaction(tx)
    archive = deepcopy(turn.archive)
    upgrade_archive(archive)
    graph = archive.package.lessons[lid]
    branch = graph.branches[graph.current_branch]
    original, plan = schedule(archive, lid, script)
    refs = branch_replay(archive, lid)["document_refs"]
    start = next(
        (i for i, (old, index) in enumerate(plan) if index is not None or old.id != original[i]), None
    )
    if not start:
        raise RidocV3Error("No change to the lesson.")
    ids = original[:start]
    if start < len(original):
        branch = _fork(store, owner, archive, graph, ids, digest([lid, tx]))
    state = branch_replay(archive, lid, branch.name)
    base = state["document"]
    blocks = []
    actor = store._contributor(owner) if hasattr(store, "_contributor") else None
    answer = None
    timestamp = now_iso()
    linked = {}

    def push(node, *, retained=False):
        nonlocal state
        key = f"{lid}/{node.id}"
        if key in archive.nodes:
            raise RidocV3ConflictError("Duplicate lesson step.")
        if not retained and hasattr(store, "_record_node"):
            store._record_node(node, archive, actor, "ai")
        archive.nodes[key] = node
        capture_node(archive, node, state)
        state = state_result(archive, node.output_state_ref)
        graph.node_order.append(node.id)
        ids.append(node.id)

    def board(after, transaction, label, origin=None):
        before = state["document"]
        if not document_changed(before, after):
            return
        if origin is None or blocks:
            after = review_board_change(before, after, authored=True, recover_local=True)
        if not document_changed(before, after):
            return
        action = build_document_action(
            before,
            after,
            versions=state["versions"],
            document_version=state["document_version"],
            structure_version=state["structure_version"],
            allow_local=False,
        )
        identity = digest([lid, transaction, "C"])[:24]
        push(
            RidocDocumentNode(
                id="c_" + identity,
                lesson_id=lid,
                branch_name=branch.name,
                parent_ids=[ids[-1]],
                created_at=timestamp,
                transaction_id=transaction,
                action_id="action_" + identity,
                before_document_ref=state["document_ref"],
                after_document_ref=store_document(archive.documents, after),
                label=label,
                document_action=action,
                source=origin.source if origin else "ai",
                resource_refs=origin.resource_refs if origin else [],
                evidence_ids=origin.evidence_ids if origin else [],
                decision_metadata=deepcopy(origin.decision_metadata) if origin else {},
            ),
            retained=origin is not None,
        )

    for position, (old, index) in enumerate(plan[start:], start):
        if position % 32 == 0:
            turn.check()
        step = script.steps[index] if index is not None else None
        transaction = "arrange-" + digest([lid, tx, position])
        if isinstance(old, RidocDocumentNode):
            base = BoardDocument.model_validate(archive.documents[refs[old.id]])
            board(_extend(base, blocks), linked.get(old.transaction_id, transaction), old.label, old)
            continue
        retained = step is None and not script.order
        if step is None:
            prompt, reply, source = old.user_message, old.assistant_message, old.assistant_source
            meta = deepcopy(old.decision_metadata)
            meta.pop("original_message_digest", None)
            meta.pop("lesson_arranged", None)
        else:
            prompt = step.prompt.strip() or old.user_message
            reply = step.answer.strip()
            if old and not authored(old):
                source, meta = "pi_revised", {}
            else:
                kind = step.kind
                if old and not step.prompt.strip() and authored(old):
                    kind = old.assistant_source.rsplit("_", 1)[-1]
                source = "pi_authored_" + kind
                meta = dict(
                    user_message_origin="authored_learning_prompt",
                    dialogue_kind="explain" if kind == "lecture" else kind,
                )
        if old:
            meta["arranged_from"] = old.id
        if answer is None and not retained:
            transaction = tx
            answer = reply
            meta.update(lesson_arranged=True, original_message_digest=digest([turn.request.message.strip()]))
        if old and index not in increments:
            linked[old.transaction_id] = transaction
        node = RidocMessageNode(
            id="m_" + digest([lid, transaction, "M"])[:24],
            lesson_id=lid,
            branch_name=branch.name,
            parent_ids=[ids[-1]],
            created_at=timestamp,
            transaction_id=transaction,
            user_message=prompt,
            assistant_message=reply,
            assistant_source=source,
            document_ref=state["document_ref"],
            decision_metadata=meta,
            resource_refs=old.resource_refs if step is None else [],
            evidence_ids=old.evidence_ids if step is None else [],
        )
        push(node, retained=step is None)
        if index in increments:
            fragment = build_document(title=base.title, content_text=increments[index])
            if is_document_empty(fragment):
                raise RidocV3Error("Empty lesson board increment.")
            _append_stage(blocks, fragment)
            try:
                board(_extend(base, blocks), transaction, prompt[:100])
            except BoardValidationError as exc:
                exc.lesson_step = index
                raise
            # Subsequent increments must extend the validated rich blocks, including
            # any already repaired formulas, not a fresh projection of their sources.
            offset = 0 if is_document_empty(base) else len(base.content_json.get("content", []))
            blocks[:] = deepcopy(state["document"].content_json["content"][offset:])
    if not answer:
        raise RidocV3Error("Missing lesson result.")
    graph.updated_at = timestamp
    branch.head_node_id = ids[-1]
    set_branch_sequence(archive, lid, branch.name, ids)
    if branch_replay(archive, lid)["document_ref"] != state["document_ref"]:
        raise RidocV3Error("Invalid final board.")
    return Prepared(archive, tx, answer)


def commit(store, owner, package, lesson, transaction, revision):
    turn = current()
    if not turn or not turn.arrangement:
        return None
    c = turn.context
    result = turn.arrangement
    if (
        store is not c.store
        or (owner, package, lesson) != (c.owner_user_id, c.package_id, c.lesson_id)
        or revision != turn.revision
        or transaction != result.transaction
        or not turn.request.allow_multi_node_edit
        or turn.additional
        or turn.request.history_branch_action
    ):
        raise RidocV3ConflictError("Lesson editing scope changed.")

    def apply(archive):
        turn.check()
        store.assert_turn_not_deleted(
            owner_user_id=owner, package_id=package, lesson_id=lesson, transaction_id=transaction
        )
        if archive.revision.value != revision or store._transaction_exists(archive, transaction):
            raise RidocV3ConflictError("The lesson changed while composing.")
        # Swapping the validated in-memory image is safe only under this exact
        # archive's lock and revision. The normal writer verifies and replaces it.
        for field in (
            "manifest",
            "package",
            "nodes",
            "documents",
            "document_states",
            "node_refs",
            "range_proofs",
            "range_traces",
        ):
            setattr(archive, field, getattr(result.candidate, field))

    if turn.job:
        turn.job.committing()
    return store.mutate(owner, package, revision, apply)
