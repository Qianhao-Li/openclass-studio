from copy import deepcopy
from pathlib import Path

import pytest
from openclass_core.services.interactive_visuals.assets import parse_artifact
from openclass_core.services.rich_document import rebuild_document_from_content_json
from openclass_core.services.ridoc_v3 import RidocV3Error, read_ridoc_v3
from openclass_core.services.ridoc_workspace_store import RidocWorkspaceStore


def test_multiple_tables_round_trip_review_and_retry(tmp_path):
    archive = read_ridoc_v3(Path(__file__).parent / "fixtures/complex-data.ridoc")
    assert archive.manifest["spec_version"] == "3.8"
    store = RidocWorkspaceStore(tmp_path / "courses", tmp_path / "index")
    first = store.import_archive("reader", archive)
    package = store.load_package("reader", package_id=first.package_id)
    lesson = package.lessons[0]
    scope = dict(owner_user_id="reader", package_id=package.id, lesson_id=lesson.id)
    old = lesson.board_document
    tree = deepcopy(old.content_json)
    tree["content"][0]["content"][2]["content"][1]["content"][0]["content"][0][
        "text"
    ] = "15"
    proposed = rebuild_document_from_content_json(old, tree)
    args = {
        **scope,
        "expected_revision": first.revision,
        "document": proposed,
        "transaction_id": "source-edit",
    }
    second = store.commit_document(**args)
    assert store.commit_document(**args).revision == second.revision
    after = (
        store.load_package("reader", package_id=package.id).lessons[0].board_document
    )
    nodes = after.content_json["content"]
    assert (
        nodes[2]["content"][2]["content"][1]["content"][0]["content"][0]["text"] == "34"
    )
    assert (
        nodes[2]["content"][2]["content"][2]["content"][0]["content"][0]["text"] == "19"
    )
    original_hash = old.content_json["content"][4]["attrs"]["artifactHash"]
    revised_hash = nodes[4]["attrs"]["artifactHash"]
    assert original_hash != revised_hash
    ar = read_ridoc_v3(Path(second.path))

    def chart(d):
        return [
            s["data"] for s in parse_artifact(ar.assets[d], d).spec.payload["series"]
        ]

    assert chart(original_hash) == [[10, 12], [3, 4], [13, 16]]
    assert chart(revised_hash) == [[10, 15], [3, 4], [13, 19]]
    entries = nodes[5]["attrs"]["dataReview"]["entries"]
    assert [e.get("question") for e in entries if "pending" in e] == [0]
    tree = deepcopy(after.content_json)
    for node in [tree["content"][3], tree["content"][5]]:
        rule = node["attrs"]["dataReview"]
        rule["accept"] = {
            e["id"]: e["pending"] for e in rule["entries"] if "pending" in e
        }
    confirmed = store.commit_document(
        **scope,
        expected_revision=second.revision,
        document=rebuild_document_from_content_json(after, tree),
        transaction_id="confirm-reading",
    )
    restored = read_ridoc_v3(Path(confirmed.path))
    final = (
        store.load_package("reader", package_id=package.id).lessons[0].board_document
    )
    assert all(
        "bindingStatus" not in n["attrs"] and "accept" not in n["attrs"]["dataReview"]
        for n in final.content_json["content"][3::2]
    )
    assert len(restored.package.lessons[lesson.id].node_order) == 5
    damaged = deepcopy(restored)
    damaged.manifest["spec_version"] = "3.7"
    from openclass_core.services.interactive_visuals.ridoc import (
        validate_interactive_archive,
    )

    with pytest.raises(RidocV3Error, match="3.8"):
        validate_interactive_archive(damaged, require_version=True)
