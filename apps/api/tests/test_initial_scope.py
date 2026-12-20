"""Synthetic cases. Only the classifier's structured observations are supplied here."""

import pytest

from openclass_core.models import ChatRequest, TurnDecision, GuidedRequirementDiscovery, GuidedRequirementEntryPoint
from openclass_core.services.blank_board_intake import (
    ActiveRequirementState, BlankBoardTurnDecision, evaluate_blank_board_decision,
    force_blank_board_generation_if_requested,
)
from openclass_core.services.initial_scope import bind_scope, pending_choice


def observation(**kw):
    return BlankBoardTurnDecision.model_validate({
        "intent": "learning_need", "teaching_type": "knowledge_point",
        "content_is_specific": True, "learning_content": "用条件式表达礼貌的请求",
        "chatbot_message": "要从哪一点开始？", "teaching_plan": "Use two examples.",
        "reason": "Synthetic intake", **kw,
    })


def route(message, signal, decision, pending=None):
    turn = TurnDecision(intent="learning_need", initial_scope=signal, reason="Synthetic route")
    prior = ActiveRequirementState(phase="collecting", choice=pending) if pending else ActiveRequirementState()
    decision = bind_scope(decision, ChatRequest(message=message), prior, turn)
    result = evaluate_blank_board_decision(decision, previous_requirement=None)
    return force_blank_board_generation_if_requested(decision, result)


@pytest.mark.parametrize("message,signal,action,ready", [
    ("请讲解法语条件式的礼貌用法", "concrete", "generate_board", True),
    ("我是零基础", "background", "generate_board", False),
    ("我能看懂简单句", "background", "none", False),
    ("I struggle with speaking.", "background", "generate_board", False),
    ("J’ai le niveau B2.", "background", "none", False),
    ("我想学法语，先给我几个方向", "broad", "none", False),
    ("只推荐一些知识点", "background", "generate_board", False),
    ("What should I learn?", "unspecified", "none", False),
    ("先别写，我只是在想", "background", "none", False),
])
def test_user_authority_is_independent_of_model_focus(message, signal, action, ready):
    result = route(message, signal, observation(requested_action=action, scope_quote=message,
                   current_level=message, zero_baseline_confirmed="零基础" in message))
    assert result.ready_for_board is ready
    assert not result.clarification.forced_start


@pytest.mark.parametrize("message,signal,focused,ready", [
    ("写一份保洁服务协议，按月结算", "concrete", True, True),
    ("写一份合同", "broad", True, False),
    ("写一份合同", "concrete", False, False),
    ("Write a document", "broad", False, False),
    ("Draft a delay notice for our customers", "concrete", True, True),
    ("Crée un document", "broad", False, False),
    ("先比较几种写法", "background", True, False),
])
def test_requested_document_needs_a_defined_subject(message, signal, focused, ready):
    result = route(message, signal, observation(requested_action="generate_board", product="document",
                   learning_content=message, scope_quote=message, content_is_specific=focused))
    assert result.ready_for_board is ready
    if ready:
        assert 'document itself' in result.teaching_plan


def choices(target="learning_content", product="lesson"):
    options = ["过去时叙事", "礼貌请求"] if product == "lesson" else ["场地租赁", "设备维护"]
    decision = observation(product=product, content_is_specific=False,
        requested_action="generate_board" if product == "document" else "none",
        chatbot_message="请选择要生成的内容。A. " + options[0] + " B. " + options[1],
        guidance=GuidedRequirementDiscovery(selection_target=target, entry_point_options=[
            GuidedRequirementEntryPoint(title=o, description=o, answer_value=o) for o in options]))
    return pending_choice(decision)


@pytest.mark.parametrize("reply,number,target,ready", [
    ("B", 2, "learning_content", True), ("第二个", 2, "learning_content", True),
    ("B", 1, "learning_content", False), ("B", 2, "current_level", False),
    ("B", 2, "target_scenario", False), ("好", 0, "learning_content", False),
    ("C", 3, "learning_content", False), ("B", 2, None, False),
])
def test_selection_uses_the_offered_content_not_a_profile_choice(reply, number, target, ready):
    result = route(reply, "choice", observation(requested_action="select_content", scope_quote=reply,
        choice_index=number, learning_content="unrelated model proposal"), choices(target) if target else None)
    assert result.ready_for_board is ready
    if ready:
        assert result.requirement.learning_content == "礼貌请求"


@pytest.mark.parametrize("target,accepted", [("learning_content", True), ("current_level", False), (None, False)])
def test_purpose_completes_a_pending_draft_without_second_confirmation(target, accepted):
    answer = "劳务合同，用于新员工入职签约"
    result = route(answer, "choice", observation(product="document", requested_action="specify",
                   learning_content=answer, scope_quote=answer), choices(target,"document") if target else None)
    assert result.ready_for_board is accepted


@pytest.mark.parametrize("msg,signal,quote,allowed", [
    ("请制定四周阅读计划", "study_plan", "四周阅读计划", True),
    ("请教我如何概括段意", "concrete", "概括段意", False),
    ("我基础薄弱", "background", "我基础薄弱", False),
    ("只想练习阅读", "unspecified", "阅读计划", False),
])
def test_study_plan_requires_its_own_request(msg, signal, quote, allowed):
    result = route(msg, signal, observation(product="study_plan", requested_action="generate_board",
                   learning_content="四周阅读计划", scope_quote=quote))
    assert result.ready_for_board is allowed


def test_no_quote_from_a_suggestion_or_fabricated_history():
    decision = observation(requested_action="generate_board", scope_quote="用条件式表达礼貌的请求")
    assert not route("我只会一点", "concrete", decision).ready_for_board
    assert not route("我只会一点", "unspecified", decision).ready_for_board


@pytest.mark.parametrize("reply,target,expected", [
    ("选第二个，就用它生成板书。", "learning_content", True),
    ("选第二个，就用它生成板书。", "current_level", False),
    ("选第二个，就用它生成板书。", "bottleneck", False),
    ("选第二个，就用它生成板书。", None, False),
    ("好", "learning_content", False),
    ("D", "learning_content", False),
])
def test_reconcile_explicit_generation_with_server_options(reply, target, expected):
    result = route(reply, "choice", observation(requested_action="generate_board", scope_quote=reply),
                   choices(target) if target else None)
    assert result.ready_for_board is expected
    if expected:
        assert result.requirement.learning_content == "礼貌请求"


def test_follow_up_after_a_level_must_offer_actual_content():
    from types import SimpleNamespace
    from openclass_core.services.initial_scope import ensure_guidance
    calls = []
    def parse(**kwargs):
        calls.append(kwargs["schema"])
        return SimpleNamespace(output_parsed={"question": "先从哪一项生成板书？",
            "topics": ["用条件式礼貌点餐", "用过去时讲述昨天发生的事"],
            "recommendation": "建议先学第一项，容易开口。"}, activity=[])
    raw = observation(current_level="能读简单句", learning_content="法语",
        content_is_specific=False, guidance=GuidedRequirementDiscovery(selection_target="bottleneck"))
    corrected = ensure_guidance(raw, raw, ChatRequest(message="能读简单句"), ActiveRequirementState(),
        TurnDecision(intent="learning_need", initial_scope="background", reason="level"),
        SimpleNamespace(parse_structured=parse), None, lambda _:None)
    assert not corrected.content_is_specific
    assert corrected.requested_action == "none"
    assert len(calls) == 1
    assert pending_choice(corrected)["items"] == ["用条件式礼貌点餐", "用过去时讲述昨天发生的事"]
    assert corrected.guidance.selection_target == "learning_content"


@pytest.mark.parametrize("verb", ["好", "确认", "yes", "go ahead", "生成", "oui"])
def test_plain_agreement_needs_one_specific_pending_proposal(verb):
    proposal = choices()
    accepted = observation(requested_action="select_content", scope_quote=verb, choice_index=1)
    assert not route(verb, "choice", accepted, proposal).ready_for_board
    assert not route(verb, "concrete", accepted.model_copy(update={"requested_action":"generate_board"})).ready_for_board
    assert route(verb, "choice", accepted, {**proposal, "items": ["语序"]}).ready_for_board


def test_unrequested_plan_does_not_become_pending_authority():
    blocked = observation(product="study_plan", requested_action="generate_board", scope_quote="我零基础")
    assert not route("我零基础", "background", blocked).ready_for_board
    assert not route("我零基础", "unspecified", blocked).ready_for_board


@pytest.mark.parametrize("signal,subject,remember", [
    ("background", "法语", True), ("unspecified", "猜测的主题", False), ("background", "", False),
])
def test_level_only_suggestions_can_be_picked_on_the_following_turn(signal, subject, remember):
    raw = observation(intent="unclear", learning_content=subject, teaching_type=None,
        current_level="零基础", content_is_specific=False, chatbot_message="A. 问候 B. 数字",
        guidance=GuidedRequirementDiscovery(entry_point_options=[
            GuidedRequirementEntryPoint(title=t, description=t) for t in ["问候", "数字"]]))
    bound = bind_scope(raw, ChatRequest(message="我的法语完全零基础。"), ActiveRequirementState(),
                       TurnDecision(intent="learning_need", initial_scope=signal, reason="Placement"))
    offer = pending_choice(bound)
    assert bool(offer) is remember
    outcome = evaluate_blank_board_decision(bound, previous_requirement=None)
    assert not outcome.ready_for_board
    if remember:
        assert outcome.requirement.current_level == "零基础"
        chosen = route("B", "choice", observation(requested_action="select_content", choice_index=2,
                       scope_quote="B"), offer)
        assert chosen.ready_for_board and chosen.requirement.learning_content == "数字"
