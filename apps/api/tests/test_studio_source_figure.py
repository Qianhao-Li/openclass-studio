"""A locally authored figure retains only its checked diagram and offline viewer in the course."""

import json
import hashlib
import io
from types import SimpleNamespace

from PIL import Image
import pytest

from openclass_core.models import CoursePackage, SourceVisualEvidence
from openclass_core.services import board_asset_store
from openclass_core.services.board_visual_insertion import (
    apply_board_insertion_plan, build_board_insertion_plan, derive_board_visual_placements,
)
from openclass_core.services.interactive_visuals.assets import parse_artifact
from openclass_core.services.lesson_factory import create_empty_lesson
from openclass_core.services.rich_document import build_document
from openclass_core.services.ridoc_workspace_store import RidocWorkspaceStore
from openclass_core.services.source_figure_redraw import SourceFigure
from openclass_core.services.staged_board_assets import stage_board_assets


def source_figure_course(root, monkeypatch, *, approved=True):
    store = RidocWorkspaceStore(root / "courses", root / "index.sqlite")
    monkeypatch.setattr(board_asset_store, "_default_store",
                        board_asset_store.BoardAssetStore(root / "board.sqlite", root / "images"))
    lesson = create_empty_lesson("Work and displacement")
    package = CoursePackage(title="Synthetic source figures", summary="", lessons=[lesson])
    base = store.create_from_package("author", package)
    archive = store.load_archive("author", package_id=package.id)
    picture = io.BytesIO()
    Image.new("RGB", (40, 32), "blue").save(picture, format="PNG")
    raw = picture.getvalue()
    evidence = SourceVisualEvidence(visual_id="figure", source_ingestion_id="worksheet", anchor_status="verified",
                                    content_hash=hashlib.sha256(raw).hexdigest(), caption="Work versus displacement")
    figure = SourceFigure(form="line_chart", title="Work versus displacement",
        description="A 3 N force does 15 J of work over 5 m.",
        data={"x_label":"Displacement (m)", "y_label":"Work (J)", "x":[0, 2, 5],
              "series":[{"name":"Work", "values":[0, 6, 15]}]})
    plan = build_board_insertion_plan([evidence], allow_editable_recreation=False,
                                      reviewed_redraws={"figure": figure} if approved else {})
    doc = build_document(document_id=lesson.board_document.id, title=lesson.title,
                         content_text=f"A constant force acts along the motion.\n\n{plan.items[0].marker}")
    with stage_board_assets(owner_user_id="author", archive=archive) as staged:
        result = apply_board_insertion_plan(doc, plan=plan, placements=derive_board_visual_placements(doc, plan=plan),
            owner_user_id="author", lesson_id=lesson.id, visual_bytes_resolver=lambda _key: (evidence, raw),
            strict_positions=True)
        resources = staged.document_payloads(result.document)
        assert not staged.document_payloads(lesson.board_document)
        saved = store.commit_turn(owner_user_id="author", package_id=package.id, lesson_id=lesson.id,
            expected_revision=base.revision, transaction_id="worksheet", user_message="Explain the readings.",
            assistant_message="Work grows with displacement.", document=result.document,
            resource_refs=list(resources), asset_payloads=resources)
    return store, saved, package.id, lesson.id, evidence, result


@pytest.mark.parametrize("approved", [True, False])
def test_local_source_figure_replays_after_save(tmp_path, monkeypatch, approved):
    store, _, package_id, lesson_id, evidence, result = source_figure_course(tmp_path, monkeypatch, approved=approved)
    archive = store.load_archive("author", package_id=package_id)
    reopened = store.load_package("author", package_id=package_id).lessons[0].board_document
    assert [b["type"] for b in reopened.content_json["content"]] == (["paragraph", "interactiveVisualBlock"]
                                                                    if approved else ["paragraph", "resourceVisualBlock"])
    if approved:
        digest = reopened.content_json["content"][-1]["attrs"]["artifactHash"]
        artifact = parse_artifact(archive.assets[digest], digest)
        assert artifact.spec.engine == "echarts"
        assert artifact.spec.payload["series"][0]["data"] == [[0, 0], [2, 6], [5, 15]]
        assert artifact.resource_hashes() <= archive.assets.keys() and evidence.content_hash not in archive.assets
        assert archive.manifest["spec_version"] == "3.7"
    else:
        assert result.original_visual_ids == [evidence.visual_id] and evidence.content_hash in archive.assets


if __name__ == "__main__":
    from pathlib import Path
    from tempfile import TemporaryDirectory
    import shutil
    import sys

    with TemporaryDirectory() as folder, pytest.MonkeyPatch.context() as patch:
        _, saved, *_ = source_figure_course(Path(folder), patch)
        shutil.copyfile(saved.path, sys.argv[1])


def test_comparison_with_a_ratio_preserves_writer_markdown():
    from openclass_core.services.rich_document import looks_like_html_content
    assert not looks_like_html_content(r"At half speed, \(v<P/f\). Next compare \(a>0\).")
    assert looks_like_html_content('<p title="a > b">Text</p>')


def test_replacement_must_be_verified_with_the_original_pixels():
    from openclass_core.services.original_visual_preparation import OriginalVisualReview
    from openclass_core.services.source_figure_redraw import assess_presentation
    replacement = {"form":"mindmap", "title":"Relations", "description":"The two source categories.",
                   "data":{"label":"Whole", "children":[{"label":"Group A"},{"label":"Group B"}]}}
    calls=[]
    def review(candidate, instructions):
        calls.append(candidate)
        correcting = candidate is None
        return OriginalVisualReview(decision="approve", readable=True, complete=True, useful=True,
            reason="Both labels checked", redraw_faithful=not correcting,
            corrected_redraw_json=json.dumps(replacement) if correcting else "")
    _, accepted, _ = assess_presentation(None, can_redraw=True, review=review)
    assert len(calls)==2 and calls[0] is None and calls[1]==accepted
    assert accepted.title=="Relations"


def test_explicit_products_of_short_symbols_preserve_real_math_and_plain_prose():
    from openclass_core.services.rich_document import build_document
    from openclass_core.services.latex_validation import document_formulas
    board = build_document(title="Symbol products", content_text=r"Plain (abc). Terms \(Ab\), \(-xy\), \(pqr\). Literal `\(cd\)`.")
    assert [value for value, _ in document_formulas(board)] == ["Ab", "-xy", "pqr"]


@pytest.mark.parametrize("strict", [False, True])
def test_local_pdf_reads_the_table_header_only_with_the_context_grant(tmp_path, monkeypatch, strict):
    from reportlab.pdfgen.canvas import Canvas
    from openclass_core.models import SourceIngestionRecord, SourceQueryRef, SourceQueryScope, SourceStructure
    from openclass_core.services.lesson_factory import build_requirements
    from openclass_core.services import workspace_state
    from openclass_core.services.original_visual_preparation import (
        OriginalVisualInspection, OriginalVisualReview, prepare_original_visuals,
    )
    from openclass_core.services.source_evidence_store import SourceEvidenceStore
    from openclass_core.services.source_structure_store import SourceStructureStore
    from openclass_core.services.source_retrieval_service import SourceRetrievalService

    uploads = tmp_path / "uploads"
    (uploads / "sources").mkdir(parents=True)
    monkeypatch.setattr(workspace_state, "UPLOAD_DIR", uploads)
    monkeypatch.setenv("OPENCLASS_GOOGLE_ORIGINAL_CACHE_DIR", str(tmp_path / "originals"))
    path = uploads / "sources" / "table.pdf"
    doc = Canvas(str(path), pagesize=(200, 200))
    doc.drawString(20, 160, "Table 1: Header")
    doc.showPage()
    doc.drawString(20, 160, "Table 1: Continuation")
    doc.save()
    db = tmp_path / "sources.sqlite"
    store = SourceEvidenceStore(db)
    structures = SourceStructureStore(db)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    source = store.save_source(SourceIngestionRecord(owner_user_id="owner", package_id="course",
        title="Table", file_name=path.name, mime_type="application/pdf", source_type="local_file", status="ready",
        metadata={"local_source_path": str(path), "content_hash": digest, "catalog_pipeline": "ai_directory_v1"}))
    structures.save_structure_bundle(structure=SourceStructure(owner_user_id="owner",
        package_id="course", source_ingestion_id=source.id, catalog_version=1, source_content_hash=digest,
        status="ready"), chapters=[], chunks=[])
    scope = SourceQueryScope(mode="page_range", refs=[SourceQueryRef(source_ingestion_id=source.id,
        source_content_hash=digest, page_start=2, page_end=2, pdf_context="strict" if strict else "nearby")])
    retrieval = SourceRetrievalService(evidence_store=store, structure_store=structures).retrieve(
        owner_user_id="owner", package_id="course", lesson_id="lesson", query="Read the table", scope=scope)
    delivery = retrieval.original_delivery
    original = delivery.evidence_items[0]

    class Model:
        def parse_structured(self, *, schema, **kwargs):
            if schema is OriginalVisualInspection:
                return SimpleNamespace(output_parsed={"inspected_evidence_ids": [original.id], "candidates": [
                    {"evidence_id": original.id, "bbox": [0, 0, 1, 1],
                     "continues_previous": True, "teaching_reason": "Read the table header"}]})
            assert schema is OriginalVisualReview and not strict
            assert len(kwargs["image_inputs"]) == 2
            return SimpleNamespace(output_parsed={"decision": "approve", "readable": True, "complete": True,
                                                  "useful": True, "reason": "The original pages are readable"})

    result = prepare_original_visuals(delivery, frozen_requirement=build_requirements("Read the table"),
        adapter=Model(), owner_user_id="owner", package_id="course")
    assert [item.page_start for item in result.evidence] == ([] if strict else [1, 2])
    assert bool(result.missing) == strict


@pytest.mark.parametrize("height,opacity,blocked", [(0, 1, False), (20, 0, False), (20, 1, True)])
def test_board_layout_checks_painted_boxes_only(height, opacity, blocked):
    from openclass_core.models import BoardDocument
    from openclass_core.services.board_browser_review import _inspect_projection

    visual = '<div data-checked-block="0"><div data-type="interactive-visual-block" style="width:40px;height:20px"></div></div>'
    sibling = (f'<div data-checked-block="1"><div style="position:relative;top:-15px;'
               f'width:40px;height:{height}px;opacity:{opacity};background:navy"></div></div>')
    settings = BoardDocument(title="Measurements").page_settings.model_dump(mode="json")
    issues = _inspect_projection(visual + sibling, json.dumps(settings))["issues"]
    assert issues == ([{"block": 0, "kind": "covered"}] if blocked else [])
