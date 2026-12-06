from copy import deepcopy
from pathlib import Path

from openclass_core.services.interactive_visuals.assets import parse_artifact
from openclass_core.services.rich_document import rebuild_document_from_content_json
from openclass_core.services.ridoc_v3 import read_ridoc_v3
from openclass_core.services.ridoc_workspace_store import RidocWorkspaceStore


def test_record_view_survives_import_save_retry_reopen_and_history(tmp_path):
    incoming = read_ridoc_v3(Path(__file__).parent / "fixtures/bound-records.ridoc")
    store = RidocWorkspaceStore(tmp_path / "courses", tmp_path / "index.sqlite")
    item = store.import_archive("reader", incoming)
    package = store.load_package("reader", package_id=item.package_id)
    lesson = package.lessons[0]
    original = lesson.board_document
    tree = deepcopy(original.content_json)
    tree["content"][0]["content"][2]["content"][2]["content"][0]["content"][0]["text"] = "19"
    candidate = rebuild_document_from_content_json(original, tree)
    args = dict(owner_user_id="reader", package_id=item.package_id, lesson_id=lesson.id,
                expected_revision=item.revision, transaction_id="edit-record", document=candidate)
    saved = store.commit_document(**args)
    assert store.commit_document(**args).revision == saved.revision
    archive = read_ridoc_v3(Path(saved.path))
    opened = store.load_package("reader", package_id=item.package_id).lessons[0].board_document
    nodes = opened.content_json["content"]
    assert nodes[1] == original.content_json["content"][1]
    assert nodes[2]["attrs"]["componentId"] == "records"
    binding = nodes[2]["attrs"]["tableBinding"]
    assert binding == original.content_json["content"][2]["attrs"]["tableBinding"]
    assert binding["table"] == nodes[0]["attrs"]["blockId"] and binding["version"] == 2
    graph = archive.package.lessons[lesson.id]
    readings = []
    for node_id in graph.node_order:
        node = archive.nodes[f"{lesson.id}/{node_id}"]
        ref = getattr(node, "after_document_ref", None)
        if not ref:
            continue
        blocks = archive.documents[ref]["content_json"]["content"]
        attrs = next((b["attrs"] for b in blocks if b["type"] == "interactiveVisualBlock"), None)
        if attrs:
            digest = attrs["artifactHash"]
            source = parse_artifact(archive.assets[digest], digest).spec.payload
            raw = blocks[0]["content"][2]["content"][2]["content"][0]["content"][0]["text"]
            assert '"first":17,"last":' + raw + '}' in source
            readings.append((int(raw), attrs.get("tableBinding", {}).get("version")))
    assert readings == [(24, None), (12, 2), (19, 2)]


def test_scoped_history_write_keeps_legacy_siblings_exact_and_allocates_ids_to_new_blocks(tmp_path):
    from openclass_core.services.history import commit_operations, current_head_commit

    source = read_ridoc_v3(Path(__file__).parent / "fixtures/bound-records.ridoc")
    store = RidocWorkspaceStore(tmp_path / "legacy", tmp_path / "legacy.sqlite")
    entry = store.import_archive("reader", source)
    lesson = store.load_package("reader", package_id=entry.package_id).lessons[0]
    tree = deepcopy(lesson.board_document.content_json)
    # Older courses can identify a component with only componentId and artifactHash.
    tree["content"][-1]["attrs"].pop("blockId")
    original = rebuild_document_from_content_json(lesson.board_document, tree)
    lesson.board_document = original
    current_head_commit(lesson).snapshot = original.model_copy(deep=True)
    commit_operations(lesson, [], "Conversation", "Ordinary reply", metadata={"kind": "basic_chat"})
    assert current_head_commit(lesson).snapshot.content_json == tree
    next_tree = deepcopy(tree)
    next_tree["content"][1]["content"][0]["text"] = "Verified observation."
    next_tree["content"].insert(0, {"type":"paragraph", "content":[{"type":"text","text":"A new paragraph."}]})
    changed = rebuild_document_from_content_json(original, next_tree)
    commit_operations(lesson, [], "Board edit", "Edit one paragraph and insert a note.", changed,
                      metadata={"kind": "board_document_mutation"})
    saved = current_head_commit(lesson).snapshot.content_json["content"]
    assert saved[1] == tree["content"][0] and saved[3] == tree["content"][2]
    assert saved[0]["attrs"]["blockId"]
    assert saved[2] == next_tree["content"][2]


def test_history_does_not_guess_which_identical_unlocated_paragraph_was_new():
    from openclass_core.services.history import ensure_document_block_ids
    from openclass_core.services.rich_document import build_document

    old = build_document(title="Legacy paragraphs", content_text="A paragraph.")
    tree = deepcopy(old.content_json)
    tree["content"][0].get("attrs", {}).pop("blockId", None)
    old = rebuild_document_from_content_json(old, tree)
    tree = deepcopy(tree)
    tree["content"].insert(0, deepcopy(tree["content"][0]))
    proposed = rebuild_document_from_content_json(old, tree)
    assert ensure_document_block_ids(proposed, unchanged_from=old).content_json == tree
