"""Regression checks for a multi-paragraph editing turn with an independent teacher."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from openclass_core.models import ChatRequest, TurnDecision
from openclass_core.services.existing_board.confirmation import standalone_confirmation
from openclass_core.services.existing_board.mutation_planner import MutationPlannerModelDraft
from openclass_core.services.existing_board.passage_execution import below_image, explicit_paragraph, requested_count
from openclass_core.services.existing_board.passage_stream import PassagePreview, TeachingStream, operation_options, passage_events
from openclass_core.services.teaching_policy import bind_teaching_decision
from test_board_task_continuity import standalone_preferences, BODY, OTHER, TEXT, editor, execute, prepared, workflow_store

cases = json.loads((Path(__file__).parent / "fixtures/lesson_execution.json").read_text())


@pytest.mark.parametrize(("value","ok"), cases["continue"])
def test_standalone_confirmation(value, ok):
    assert standalone_confirmation(ChatRequest(message=value,board_task_confirmation="confirm")) == ok
    assert not standalone_confirmation(ChatRequest(message=value))
    assert not standalone_confirmation(ChatRequest(message=value,board_task_confirmation="decline"))


@pytest.mark.parametrize(("value","ok"), cases["anchors"])
def test_local_instruction(value, ok):
    assert explicit_paragraph(value) == ok


@pytest.mark.parametrize(("value","count"), cases["edits"])
def test_paragraph_count(value,count):
    assert requested_count(value)==count


def goal(topic="扩写为四个自然段，解释读数的变化。"):
    return TurnDecision(intent="learning_need", learning_flow="teach", board_input_basis="saved_board",
                        explicit_teaching_request=True, reason="Requested a local edit and explanation.",
                        paragraph_edit={"target_hint":"图片下方那段","writing_requirements":topic})


def test_inline_progress_then_one_answer(workflow_store):
    lesson=prepared(workflow_store)
    before=lesson.board_document.content_json["content"]
    model=editor("图片下方那段")
    calls=[]
    parse=model.parse_structured
    def write(**kwargs):
        assert kwargs["schema"] is MutationPlannerModelDraft
        assert OTHER not in kwargs["user_prompt"]
        event=operation_options(kwargs["schema"])["on_text_delta"]
        data=model.mutation_draft.model_dump_json()
        for i in range(0,len(data),5):
            event(data[i:i+5])
        assert any(k=="prose" for k,_ in calls)
        return parse(**kwargs)
    def teach(**kwargs):
        directive=json.loads(kwargs["user_prompt"])["board_explanation_directive"]
        assert directive["target_excerpt"]==TEXT
        assert BODY not in kwargs["user_prompt"] and OTHER not in kwargs["user_prompt"]
        assert calls[-1] == ("prose", TEXT)
        kwargs["on_text_delta"]("第一次为七。")
        assert calls[-1] == ("answer","第一次为七。")
        kwargs["on_text_delta"]("第二次为九。")
        return SimpleNamespace(output_text="第一次为七。第二次为九。增加了二",activity=[])
    model.parse_structured=write
    model.complete_text=teach
    def show(p):
        assert p["persisted"] is False and p["index"]==3 and p["original"]==BODY
        calls.append(("prose","\n\n".join(p["paragraphs"])))
    with passage_events(show), bind_teaching_decision(goal()):
        response=execute(lesson,model,"把图片下方那段扩写为四个自然段，然后讲解。",
                         on_delta=lambda x:calls.append(("answer",x)))
    assert response.board_task_phase=="consumed"
    assert [v for k,v in calls if k=="prose"][0]==TEXT.split("\n")[0]
    assert len([1 for k,v in calls if k=="prose"])==4
    assert "".join(v for k,v in calls if k=="answer")==response.chatbot_message
    after=response.course_package.lessons[-1].board_document.content_json["content"]
    assert before[:3]==after[:3] and before[4:]==after[7:]
    assert not operation_options(MutationPlannerModelDraft)


def test_only_repair_wrong_count_on_same_target(workflow_store):
    lesson=prepared(workflow_store)
    model=editor("图片下方那段")
    parse=model.parse_structured
    def write(**kw):
        if kw["schema"] is MutationPlannerModelDraft:
            model.mutation_draft.operations[0].content_markdown = TEXT if model.parse_calls else "只改了一个段落。"
        return parse(**kw)
    model.parse_structured=write
    with bind_teaching_decision(goal()):
        response=execute(lesson,model,"把图片下方那段扩写为四个自然段，然后讲解。")
    assert response.board_task_phase=="consumed"
    assert len(model.parse_calls)==2 and "exactly 4" in model.parse_calls[1]["system_prompt"]
    assert "只改了一个段落" not in response.course_package.lessons[-1].board_document.content_text


def test_ambiguous_figure_and_quoted_other_subject(workflow_store):
    lesson=prepared(workflow_store)
    msg="把图片下方那段扩写一下"
    assert below_image(lesson, msg, msg).focus.excerpt==BODY
    wrong = "把“别处”的图片下方那段扩写一下"
    assert not below_image(lesson, wrong, wrong).focus
    blocks=lesson.board_document.content_json["content"]
    blocks.insert(-1,blocks[2].copy())
    assert not below_image(lesson,msg,msg).focus


def test_no_stream_on_cancellation_or_other_operation():
    writes=[]
    active=[True]
    stream=PassagePreview(writes.append,SimpleNamespace(document_id="d"),0,BODY,lambda:not active[0])
    def op(action="edit",text="第一句。第二"):
        return {"operations":[{"action":action,"binding":{"kind":"target_range","position":"replace"},
                               "content_markdown":text}],"reason":"Private planning."}
    for data in [op("delete"),op(text="<script>unsafe。</script>"),op(text="**bold**。"),
                 {"operations":[*op()["operations"],*op()["operations"]]}]:
        stream.reset()
        stream.feed(json.dumps(data,ensure_ascii=False))
    assert not writes
    stream.reset()
    stream.feed(json.dumps(op(),ensure_ascii=False))
    assert writes[-1]["paragraphs"]==["第一句。"]
    stream.reset()
    assert writes[-1]["paragraphs"]==[]
    active[0]=False
    stream.feed(json.dumps(op(),ensure_ascii=False))
    assert len(writes)==2


def test_teacher_flushes_once_and_honors_stop():
    sent=[]
    stream=TeachingStream(sent.append,lambda:False)
    for text in ("  First part."," Next", " sentence!", "\n\n","An ending"):
        stream.feed(text)
    assert "".join(sent)=="First part. Next sentence!"
    stream.finish("First part. Next sentence!\n\nAn ending")
    assert "".join(sent)=="First part. Next sentence!\n\nAn ending"
    stopped=TeachingStream(sent.append,lambda:True)
    stopped.feed("Stop.")
    stopped.finish("Stop.")
    assert "Stop." not in sent


@pytest.mark.parametrize("size", [1,2,3,5,11,23])
def test_real_wire_may_split_any_identity_or_escaped_newline(size):
    values = dict(lesson_id="lesson_123456", document_id="document_134679",
                  segment_id="seg_413", text_hash="hash_one", excerpt_hash="hash_two")
    result=[]
    view=PassagePreview(result.append,SimpleNamespace(**values),3,BODY,None)
    payload=json.dumps({"operations":[{"action":"edit","binding":{"kind":"target_range",
        "position":"replace",**values},"content_markdown":TEXT}],"extent":"paragraph",
        "destination":"current_lesson","reason":"Internal reason."},ensure_ascii=False)
    for i in range(0,len(payload),size):
        view.feed(payload[i:i+size])
    assert result[0]["paragraphs"] != TEXT.split("\n\n")
    assert result[-1]["paragraphs"] == TEXT.split("\n\n")
    assert all(p["paragraphs"] and "Internal" not in str(p) for p in result)
