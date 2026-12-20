"""A typed scene survives the same M/C transaction and portable read path as other diagrams."""
import hashlib
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from openclass_core.models import ChatRequest, ConceptObservation, CoursePackage
from openclass_core.services.interactive_visuals.local_concept_authoring import freeze_observation
from openclass_core.services.teaching_policy import bind_teaching_decision
from openclass_core.models import TurnDecision
from openclass_core.services.interactive_visuals.local_concept_authoring import add_frozen_illustration
from openclass_core.services.interactive_visuals.read_service import visual_view
from openclass_core.services.interactive_visuals.assets import parse_artifact
from openclass_core.services.lesson_factory import build_requirements, create_empty_lesson
from openclass_core.services.rich_document import build_document
from openclass_core.services.ridoc_v3 import validate_ridoc_v3
from openclass_core.services.ridoc_workspace_store import RidocWorkspaceStore
from openclass_core.services.staged_board_assets import stage_board_assets
from test_concept_illustrations import Adapter, scene_data


def make_course(root):
    store = RidocWorkspaceStore(root/"courses", root/"index.sqlite")
    lesson = create_empty_lesson("System boundary")
    package = CoursePackage(title="Two interacting objects", summary="", lessons=[lesson])
    base = store.create_from_package("author", package)
    archive = store.load_archive("author", package_id=package.id)
    message = "为什么相互作用对所选系统有不同的意义？"
    goal = ConceptObservation(subject="相互作用", question="怎样区分系统内力和外力？")
    request = ChatRequest(message=message, board_visual_mode="proactive")
    frozen = build_requirements(message)
    doc = build_document(document_id=lesson.board_document.id, title=lesson.title, content_text=(
        "# 系统边界\n\n同一对相互作用在系统边界改变时有不同的分类。只取甲时乙对甲是外力，两者一起研究时二者之间的力均为内力。\n\n判断依据是力的施力对象是否属于系统。"))
    with bind_teaching_decision(TurnDecision(intent="learning_need",reason="learning",concept_observation=goal)):
        freeze_observation(frozen,request,retry=False)
        assert frozen.concept_observation==goal
        adapter = Adapter(scene_data())
        with stage_board_assets(owner_user_id="author",archive=archive) as stage:
            result = add_frozen_illustration(doc,frozen,request,owner="author",lesson_id=lesson.id,adapter=adapter,on_activity=None,is_cancelled=None)
            assert [n["type"] for n in result.content_json["content"]] == ["heading","paragraph","interactiveVisualBlock","paragraph"]
            attrs = result.content_json["content"][2]["attrs"]
            payloads = stage.document_payloads(result)
            saved = store.commit_turn(owner_user_id="author", package_id=package.id, lesson_id=lesson.id,
                   expected_revision=base.revision, transaction_id="scoped-example", user_message=message,
                   assistant_message="已讲解", document=result, resource_refs=list(payloads), asset_payloads=payloads)
        assert len(adapter.calls)==2
        reopened=store.load_archive("author",package_id=package.id)
        validate_ridoc_v3(reopened)
        assert reopened.manifest["spec_version"]=="3.7"
        artifact=parse_artifact(reopened.assets[attrs["artifactHash"]],attrs["artifactHash"])
        assert artifact.spec.engine=="mcp-app" and 'type="radio"' in artifact.spec.payload["html"]
        assert visual_view(reopened,attrs["artifactHash"])["srcdoc"]
        assert all(hashlib.sha256(reopened.assets[dep]).hexdigest()==dep for dep in artifact.dependencies.values())
        return Path(saved.path)


def test_regenerated_figure_is_retained_in_the_saved_version(tmp_path):
    assert make_course(tmp_path).is_file()


def test_text_and_passive_modes_cannot_freeze_an_automatic_figure():
    for message,mode in [("只用文字说明系统","proactive"),("解释系统边界","on_request")]:
        lesson=create_empty_lesson("Boundary")
        request=ChatRequest(message=message,board_visual_mode=mode)
        decision=TurnDecision(intent="learning_need",reason="test",concept_observation=ConceptObservation(subject="系统",question="能看出哪个边界？"))
        with bind_teaching_decision(decision):
            frozen=build_requirements(message)
            freeze_observation(frozen,request,retry=False)
            assert frozen.concept_observation is None


if __name__=="__main__":
    import shutil
    with TemporaryDirectory() as root:
        shutil.copyfile(make_course(Path(root)),sys.argv[1])
