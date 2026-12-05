"""Portable 3.7 resources survive import, ordinary saves, and reopening."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest

from openclass_core.models import CoursePackage
from openclass_core.services.html_document_export import standalone_html
from openclass_core.services.interactive_visuals.assets import artifact_bytes
from openclass_core.services.interactive_visuals.components import ComponentArtifact, ComponentSpec
from openclass_core.services.interactive_visuals.read_service import lesson_visuals, visual_view
from openclass_core.services.lesson_factory import create_empty_lesson
from openclass_core.services.rich_document import build_document, rebuild_document_from_content_json
from openclass_core.services.ridoc_v3 import RidocV3Error, read_ridoc_v3, validate_ridoc_v3
from openclass_core.services.ridoc_workspace_store import RidocWorkspaceStore

CHART_CODE = b"""
const {channel} = window.__OC_BOARD__;
const plot = document.getElementById('board-component');
const heading = document.createElement('p');
heading.textContent = 'North: 12 kWh';
const button = document.createElement('button');
button.textContent = 'Select South';
button.onclick = () => { heading.textContent = 'South: 27 kWh'; };
plot.append(heading, button);
parent.postMessage({channel, type: 'ready'}, '*');
parent.postMessage({channel, type: 'layout', height: 120}, '*');
"""


def chart_course(root: Path, target: Path, intro: str = "Compare both regions."):
    store = RidocWorkspaceStore(root / "packages", root / "index.sqlite")
    script_hash = sha256(CHART_CODE).hexdigest()
    artifact = ComponentArtifact(
        spec=ComponentSpec(
            title="Regional energy chart",
            description="Synthetic electricity readings.",
            purpose="Compare labeled readings.",
            engine="echarts",
            payload={"series": []},
        ),
        dependencies={"script": script_hash},
    )
    raw = artifact_bytes(artifact)
    digest = sha256(raw).hexdigest()
    lesson = create_empty_lesson("Regional readings")
    lesson.board_document = build_document(title=lesson.title, content_text=intro + "\n\n$$\ny=x^2\n$$\n\n$$\nz=x^2+y^2\n$$")
    second = create_empty_lesson("Reading notes")
    package = CoursePackage(title="Synthetic energy course", summary="", lessons=[lesson, second])
    initial = store.create_from_package("author", package)
    content = deepcopy(lesson.board_document.content_json)
    content["content"].append({
        "type": "interactiveVisualBlock",
        "attrs": {"artifactHash": digest, "componentId": "chart", "title": artifact.spec.title, "height": 280},
    })
    document = rebuild_document_from_content_json(lesson.board_document, content)
    saved = store.commit_turn(
        owner_user_id="author", package_id=package.id, lesson_id=lesson.id,
        expected_revision=initial.revision, transaction_id="comparison",
        user_message="Compare the readings.", assistant_message="Read each label in kWh.",
        document=document, resource_refs=[digest, script_hash],
        asset_payloads={digest: raw, script_hash: CHART_CODE},
    )
    target.write_bytes(Path(saved.path).read_bytes())
    return package.id, lesson.id, second.id, digest, script_hash


def test_ridoc37_import_preserves_resources_across_edits(tmp_path):
    source = tmp_path / "chart.ridoc"
    package_id, lesson_id, other_id, digest, script = chart_course(tmp_path / "author", source)
    incoming = read_ridoc_v3(source)
    assert incoming.manifest["spec_version"] == "3.7"
    store = RidocWorkspaceStore(tmp_path / "reader", tmp_path / "reader.sqlite")
    imported = store.import_archive("reader", incoming)
    reopened = store.load_package("reader", package_id=package_id)
    document = reopened.lessons[0].board_document
    assert lesson_visuals(incoming, lesson_id) == {digest}
    assert lesson_visuals(incoming, other_id) == set()
    view = visual_view(incoming, digest)
    assert view["title"] == "Regional energy chart"
    assert 'sandbox="allow-scripts"' in view["srcdoc"]
    assert "North: 12 kWh" in view["srcdoc"]

    exported = standalone_html(document, archive=incoming)
    assert 'sandbox="allow-scripts"' in exported
    assert "font/woff2;base64," in exported
    assert "cdn.jsdelivr.net" not in exported

    content = deepcopy(document.content_json)
    content["content"].append({"type": "paragraph", "content": [{"type": "text", "text": "After import."}]})
    store.commit_document(
        owner_user_id="reader", package_id=package_id, lesson_id=lesson_id,
        expected_revision=imported.revision, transaction_id="reader-edit",
        document=rebuild_document_from_content_json(document, content),
    )
    edited = store.load_archive("reader", package_id=package_id)
    assert edited.manifest["spec_version"] == "3.7"
    assert edited.assets == incoming.assets
    assert lesson_visuals(edited, lesson_id) == {digest}
    del edited.assets[script]
    with pytest.raises(RidocV3Error):
        validate_ridoc_v3(edited)


if __name__ == "__main__":
    import sys

    _, lesson_id, *_ = chart_course(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:])
    print(lesson_id)
