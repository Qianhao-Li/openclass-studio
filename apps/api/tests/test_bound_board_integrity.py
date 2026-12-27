from copy import deepcopy
from pathlib import Path

from openclass_core.services.existing_board.mutation_plan import (
    BoardMutationOperation,
    BoardMutationPlan,
    BoardMutationTargetRange,
    board_document_hash,
    execute_board_mutation_plan,
    mutation_text_hash,
)
from openclass_core.services.interactive_visuals.assets import parse_artifact
from openclass_core.services.rich_document import (
    rebuild_document_from_content_json,
    document_to_markdown,
)
from openclass_core.services.ridoc_v3 import read_ridoc_v3
from openclass_core.services.ridoc_workspace_store import RidocWorkspaceStore

FIXTURE = Path(__file__).parent / "fixtures/bound-measurements.ridoc"


def test_shared_platform_fixture_retains_history_and_source_bindings_on_local_edit(tmp_path):
    incoming = read_ridoc_v3(FIXTURE)
    store = RidocWorkspaceStore(tmp_path / "courses", tmp_path / "index.sqlite")
    item = store.import_archive("student", incoming)
    package = store.load_package("student", package_id=item.package_id)
    lesson = package.lessons[0]
    original = lesson.board_document
    nodes = original.content_json["content"]
    note = deepcopy(nodes[-1])
    assert note["attrs"]["blockId"] == "lab-note" and note["attrs"]["textAlign"] == "right"
    tree = deepcopy(original.content_json)
    tree["content"][0]["content"][2]["content"][1]["content"][0]["content"][0]["text"] = "49"
    candidate = rebuild_document_from_content_json(original, tree)
    args = dict(
        owner_user_id="student",
        package_id=package.id,
        lesson_id=lesson.id,
        expected_revision=item.revision,
        transaction_id="studio-measure",
        document=candidate,
    )
    saved = store.commit_document(**args)
    assert store.commit_document(**args).revision == saved.revision
    archive = read_ridoc_v3(Path(saved.path))
    after = store.load_package("student", package_id=package.id).lessons[0].board_document
    before_chart, chart = nodes[1]["attrs"], after.content_json["content"][1]["attrs"]

    def values(digest):
        return parse_artifact(archive.assets[digest], digest).spec.payload["series"][0]["data"]

    assert values(before_chart["artifactHash"]) == [48, 46, 44]
    assert values(chart["artifactHash"]) == [48, 49, 44]
    assert (
        chart["componentId"] == before_chart["componentId"]
        and chart["tableBinding"] == before_chart["tableBinding"]
    )
    assert after.content_json["content"][-1] == note
    assert len(archive.package.lessons[lesson.id].node_order) == 5
    # A partial write in the table keeps the rich paragraph and both logical IDs intact.
    markdown = document_to_markdown(after)
    start = markdown.index("49")
    op = BoardMutationOperation(
        operation_id="cell",
        action="edit",
        content_markdown="50",
        target_range=BoardMutationTargetRange(
            start=start,
            end=start + 2,
            expected_excerpt="49",
            expected_excerpt_hash=mutation_text_hash("49"),
        ),
    )
    plan = BoardMutationPlan(
        plan_id="edit",
        base_commit_id="head",
        base_document_hash=board_document_hash(after),
        extent="paragraph",
        destination="current_lesson",
        operations=[op],
    )
    result = execute_board_mutation_plan(plan, after, current_commit_id="head")
    assert result.status == "applied", result.audit.reason
    assert result.document.content_json["content"][-1] == note


def test_confirmed_numeric_turn_commits_linked_results_in_the_same_revision(tmp_path):
    from openclass_core.services.ridoc_turns import RidocTurnOutcome, commit_ridoc_turn_outcome

    store = RidocWorkspaceStore(tmp_path / "courses", tmp_path / "db.sqlite")
    start = store.import_archive("student", read_ridoc_v3(FIXTURE))
    doc = store.load_package("student", package_id=start.package_id).lessons[0]
    tree = deepcopy(doc.board_document.content_json)
    tree["content"][0]["content"][2]["content"][1]["content"][0]["content"][0]["text"] = "47"
    result = commit_ridoc_turn_outcome(
        store,
        owner_user_id="student",
        package_id=start.package_id,
        lesson_id=doc.id,
        expected_revision=start.revision,
        outcome=RidocTurnOutcome(
            user_message="Change April speed to 47 and update the chart.",
            assistant_message="Updated the linked readings.",
            refresh_bound_data=True,
            transaction_id="linked-edit",
            document=rebuild_document_from_content_json(doc.board_document, tree),
        ),
    )
    archive = read_ridoc_v3(Path(result.path))
    lesson = store.load_package("student", package_id=start.package_id).lessons[0]
    digest = lesson.board_document.content_json["content"][1]["attrs"]["artifactHash"]
    assert parse_artifact(archive.assets[digest], digest).spec.payload["series"][0]["data"] == [
        48,
        47,
        44,
    ]
    ids = archive.package.lessons[doc.id].node_order[-2:]
    transaction = [archive.nodes[f"{doc.id}/{i}"] for i in ids]
    assert [(n.kind, n.transaction_id) for n in transaction] == [
        ("M", "linked-edit"),
        ("C", "linked-edit"),
    ]


def test_only_explicit_affirmative_linked_instructions_request_recalculation():
    from openclass_core.services.existing_board.linked_instruction import requests_linked_refresh

    for command in ("update the chart", "同步更新图表", "recalculez les résultats"):
        assert requests_linked_refresh(command, command)
        assert not requests_linked_refresh('Translate "' + command + '"', command)
        assert not requests_linked_refresh("Only edit the table. " + command, command)
    assert not requests_linked_refresh("Keep the chart and edit its title.", "update the chart")
