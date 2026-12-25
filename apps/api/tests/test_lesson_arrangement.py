"""Current user authorization, Pi tools and durable multi-step course revisions."""

from types import SimpleNamespace as Obj

import pytest

from openclass_core.models import AIModelSelection, ChatRequest, TurnDecision
from openclass_core.services import chat_service, chat_turn_gate
from openclass_core.services.course_memory import attribution
from openclass_core.services.ridoc_v3 import RidocV3ConflictError, validate_ridoc_v3
from openclass_core.services.ridoc_learning_sequence import branch_sequence, branch_replay
from openclass_core.services.codex_app_server import CodexTurnCancelledError
from openclass_core.services.teaching_agent.arrange import Dialogue, Script as Plan
from test_teaching_workspace import Script
from test_course_work_v3 import pair, _scope
from openclass_core.services.teaching_agent.arrange_intent import authorization


@pytest.mark.parametrize(
    "positive, negative, other, operation",
    [
        ("请新增三组问答，逐步写板书", "请给我三个例子", "不要新增三组问答，先解释原因", "add"),
        ("改写第1和第2个回答", "改写第一个回答", "只分析这两个回答，不要改写", "revise"),
        ("修改前两组问答并追加两组追问", "修改两个小节标题", "可以批量修改多个对话节点吗？", "mixed"),
        ("Add three dialogue turns", "Add three examples", "Do not add three dialogue turns", "add"),
        (
            "Ajoute trois questions-réponses",
            "Ajoute trois exemples",
            "N’ajoute pas trois questions-réponses",
            "add",
        ),
        ("把五轮对话重新排序", "把五个段落排序", "五轮对话的顺序有什么问题？", "order"),
    ],
)
def test_authorization_uses_only_current_explicit_multi_turn_instruction(
    positive, negative, other, operation
):
    decision = TurnDecision(
        intent="learning_need", reason="author", arrangement=operation, arrangement_quote=positive
    )
    request = ChatRequest(message=positive, allow_multi_node_edit=True)
    assert authorization(request, decision) == operation
    assert not authorization(request.model_copy(update={"allow_multi_node_edit": False}), decision)
    assert not authorization(request, decision.model_copy(update={"arrangement": "none"}))
    assert not authorization(request, decision.model_copy(update={"arrangement_quote": "not present"}))
    for text in (negative, other):
        req = request.model_copy(update={"message": text})
        assert not authorization(req, decision.model_copy(update={"arrangement_quote": text}))
        assert not authorization(req, decision)


def _run(pair, monkeypatch, actions, message, kind, tx, board="", cancel=None):
    c, _, request = _scope(pair)
    model = AIModelSelection(provider="openai", model="gpt-6.3-astra", access_method="platform_credits")

    class Teacher(Script):
        native_teaching = typed_tools = True

        def parse_structured(self, **opts):
            schema = opts["schema"]
            assert schema.__name__ == "TeachingAction"
            self.payloads.append(opts["user_prompt"])
            name, args = next(self.actions)
            return Obj(output_parsed=schema.model_validate({"calls": [{"tool": name, "arguments":args}]}),
                       activity=[])

    # Supply the same final exchanges to Pi's combined tool in a single action.
    script = []
    for name, args in actions:
        if name == "arrange_dialogue":
            items = [{k: v for k, v in row.items() if k not in {"board_goal","basis"}} for row in args.get("steps", [])]
            targets = [item for row, item in zip(args.get("steps", []), items) if row.get("board_goal")]
            script.append(("nodes", dict(operation=kind, quote=message, board_quote=board,
                                         items=items, order=args.get("order", []))))
        elif name == "write_stages":
            for row, text in zip(targets, args["markdown"], strict=True):
                row["markdown"] = text
        else:
            script.append((name,args))
    teacher = Teacher(script)
    monkeypatch.setattr(chat_turn_gate, "build_ai_execution_adapter", lambda *a, **kw: teacher)
    monkeypatch.setattr(chat_turn_gate, "resolve_text_model_selection", lambda *a, **kw: model)
    req = request.model_copy(
        update=dict(
            message=message,
            turn_id=tx,
            input_event_id=c.lesson_id + "-" + tx,
            session_id=c.lesson_id,
            text_model=model,
            allow_multi_node_edit=True,
        )
    )
    result = chat_service.process_chat_on_lesson(c.lesson_id, req, user_id="owner", is_cancelled=cancel)
    return result, teacher, req


def _steps():
    return [
        (
            "arrange_dialogue",
            {
                "steps": [
                    dict(prompt="First", answer="Answer A", board_goal="Intro"),
                    dict(prompt="Second", answer="Answer B", board_goal="Result"),
                ]
            },
        ),
        ("write_stages", {"markdown": ["## Next stage", "Value $x^2$."]}),
    ]


def _path(pair):
    c, a, _ = _scope(pair)
    return [a.nodes[c.lesson_id + "/" + n] for n in branch_sequence(a, c.lesson_id)]


def test_revise_insert_append_and_replay(pair, monkeypatch):
    reply, teacher, req = _run(
        pair,
        monkeypatch,
        _steps(),
        "Add two dialogue turns and write on the board",
        "add",
        "initial-batch",
        "write on the board",
    )
    assert reply.lesson_arranged
    assert "Answer A" not in str(teacher.payloads[-1])
    c, before, _ = _scope(pair)
    assert [m.kind for m in _path(pair)] == ["C", "M", "C", "M", "C"]
    assert "Next stage" in branch_replay(before, c.lesson_id)["document"].content_text
    assert all(attribution(n, "owner") != "self" for n in _path(pair) if n.kind == "M")
    assert chat_service.process_chat_on_lesson(c.lesson_id, req, user_id="owner").lesson_arranged
    assert _scope(pair)[1].revision == before.revision
    steps = [
        dict(replace=1, answer="Revision A"),
        dict(replace=2, prompt="New second", answer="Revision B"),
        dict(after=1, prompt="Inserted", answer="Interlude"),
        dict(prompt="Summary", answer="The result", kind="summary"),
    ]
    reply, _, _ = _run(
        pair,
        monkeypatch,
        [
            ("read_passages", dict(items=[dict(number=1), dict(number=2)])),
            ("arrange_dialogue", dict(steps=steps)),
        ],
        "改写前两组问答并追加两组追问",
        "mixed",
        "edit",
    )
    a = _scope(pair)[1]
    validate_ridoc_v3(a)
    assert reply.lesson_arranged and reply.ridoc_revision == a.revision.value
    assert (
        before.package.lessons[c.lesson_id].branches["main"]
        == a.package.lessons[c.lesson_id].branches["main"]
    )
    assert all(a.nodes[k] == v for k, v in before.nodes.items())
    assert branch_replay(a, c.lesson_id)["document"] == branch_replay(before, c.lesson_id)["document"]
    assert [m.assistant_message for m in _path(pair) if m.kind == "M"] == [
        "Revision A",
        "Interlude",
        "Revision B",
        "The result",
    ]
    assert len(a.package.lessons[a.package.lesson_order[1]].node_order) == 1
    assert [m.kind for m in _path(pair)] == ["C", "M", "C", "M", "M", "C", "M"]
    pair[0].commit_turn(
        owner_user_id="owner",
        package_id=c.package_id,
        lesson_id=c.lesson_id,
        expected_revision=a.revision.value,
        transaction_id="follow",
        user_message="Next?",
        assistant_message="Continue.",
    )
    assert _path(pair)[-1].user_message == "Next?"


def test_rollback_on_mid_batch_error(pair, monkeypatch):
    from openclass_core.services.teaching_agent import arrange_store

    before = _scope(pair)[1]
    original = arrange_store.review_board_change

    def check(prior, after, **kw):
        if "Value" in after.content_text:
            raise CodexTurnCancelledError("Cancelled at final stage")
        return original(prior, after, **kw)

    monkeypatch.setattr(arrange_store, "review_board_change", check)
    with pytest.raises(CodexTurnCancelledError):
        _run(
            pair,
            monkeypatch,
            _steps(),
            "Add two dialogue turns and write on the board",
            "add",
            "partial",
            "write on the board",
        )
    assert _scope(pair)[1].revision == before.revision


def test_no_stale_or_unread_revision_or_implicit_board(pair, monkeypatch):
    store, p = pair
    c, _, _ = _scope(pair)
    for num in (1, 2):
        store.commit_turn(
            owner_user_id="owner",
            package_id=p.id,
            lesson_id=c.lesson_id,
            transaction_id="original-" + str(num),
            expected_revision=_scope(pair)[1].revision.value,
            user_message="Learner " + str(num),
            assistant_message="Response " + str(num),
        )
    c, a, req = _scope(pair)
    work = Dialogue(Obj(archive=a, context=c, request=req, check=lambda: None), "revise", False)
    plan = Plan(steps=[dict(replace=i, answer="Adjusted " + str(i)) for i in (1, 2)])
    assert work.validate_script(plan) == "read_original_turn_1_in_full"
    work.act("read_passages", {"items": [dict(number=1), dict(number=2)]})
    plan.steps[0].prompt = "False attribution"
    assert work.validate_script(plan) == "keep_original_student_question"
    plan.steps[0].prompt = ""
    plan.steps[0].board_goal = "Write without permission"
    assert work.validate_script(plan) == "no_board_permission"
    plan.steps[0].board_goal = ""
    assert not work.validate_script(plan)
    _run(
        pair,
        monkeypatch,
        [
            ("read_passages", dict(items=[dict(number=1), dict(number=2)])),
            ("arrange_dialogue", plan.model_dump(mode="json")),
        ],
        "改写第1和第2个回答",
        "revise",
        "revise",
    )
    assert [n.user_message for n in _path(pair) if n.kind == "M"] == ["Learner 1", "Learner 2"]
    with pytest.raises(RidocV3ConflictError):
        store.commit_turn(
            owner_user_id="owner",
            package_id=p.id,
            lesson_id=c.lesson_id,
            transaction_id="stale",
            expected_revision=a.revision.value,
            user_message="Stale",
            assistant_message="Not saved",
        )


@pytest.mark.parametrize(
    "msg",
    [
        "修改第二个回答",
        "请改写第十二组问答",
        "Revise answer 2",
        "Rewrite message 31",
        "请解释「生成多个问答节点」是什么意思",
        "不要执行，示例是新增三组对话",
    ],
)
def test_a_single_ordinal_or_example_does_not_authorize_a_batch(msg):
    req = ChatRequest(message=msg, allow_multi_node_edit=True)
    d = TurnDecision(intent="learning_need", reason="ambiguous", arrangement="revise", arrangement_quote=msg)
    assert not authorization(req, d)


def test_board_denial_is_independent_of_dialogue_edits():
    from openclass_core.services.teaching_agent.arrange_intent import board_allowed

    for msg in [
        "新增三组问答，不要改板书",
        "请新增三组问答，板书不用写",
        "Add three dialogue turns without editing the board",
    ]:
        d = TurnDecision(
            intent="learning_need",
            reason="script",
            arrangement="add",
            arrangement_quote=msg.split("，")[0],
            board_write_opt_out=True,
            arrangement_board_quote=msg,
        )
        req = ChatRequest(message=msg, allow_multi_node_edit=True)
        assert authorization(req, d) == "add"
        assert not board_allowed(req, d)


def test_reordering_changes_only_the_derived_path(pair, monkeypatch):
    _run(
        pair,
        monkeypatch,
        [("arrange_dialogue", {"steps": [dict(prompt="A", answer="a"), dict(prompt="B", answer="b")]})],
        "Add two dialogue turns",
        "add",
        "new",
    )
    _run(
        pair,
        monkeypatch,
        [("arrange_dialogue", dict(order=[2, 1]))],
        "Reorder both dialogue turns",
        "order",
        "order",
    )
    assert [n.user_message for n in _path(pair) if n.kind == "M"] == ["B", "A"]


def test_revising_existing_board_stages_keeps_all_later_increments(pair, monkeypatch):
    _run(
        pair,
        monkeypatch,
        _steps(),
        "Add two dialogue turns and write on the board",
        "add",
        "initial-batch",
        "write on the board",
    )
    steps = [
        dict(replace=1, answer="A2", board_goal="First detail"),
        dict(replace=2, answer="B2", board_goal="Second detail"),
    ]
    _run(
        pair,
        monkeypatch,
        [
            ("read_passages", dict(items=[dict(number=1), dict(number=2)])),
            ("arrange_dialogue", dict(steps=steps)),
            ("write_stages", dict(markdown=["First detail", "Second detail"])),
        ],
        "Revise both answers and add to the board",
        "revise",
        "revise",
        "add to the board",
    )
    c, a, _ = _scope(pair)
    final = branch_replay(a, c.lesson_id)["document"].content_text
    assert all(item in final for item in ("First detail", "Second detail", "Next stage", "Value"))


@pytest.fixture(autouse=True)
def local_preferences(monkeypatch):
    from openclass_core.services.teaching_agent import native_sources
    monkeypatch.setattr(native_sources, "auto_source_retrieval_enabled", lambda owner: False)

@pytest.mark.parametrize("opt_out", ["不要改动板书", "请勿更改这份文档", "板书不用修改"])
def test_add_one_exchange_without_touching_the_board(opt_out):
    from openclass_core.services.teaching_agent.arrange_intent import board_allowed
    from openclass_core.services.teaching_agent.classroom_board import read_only

    text = f"在当前课末尾新增一个问答节点，题目是“样书有两份，每份有四页，一共多少页？”，回答写出算式和结论。{opt_out}。"
    request = ChatRequest(message=text, allow_multi_node_edit=True)
    decision = TurnDecision(intent="learning_need", reason="explicit add", arrangement="add",
                            arrangement_quote="新增一个问答节点", arrangement_board_quote=text)
    assert authorization(request, decision, single_target=0) == "add"
    assert read_only(text) and not board_allowed(request, decision)
    assert not authorization(request.model_copy(update={"allow_multi_node_edit": False}), decision, single_target=0)


@pytest.mark.parametrize("text", [
    "不要新增一个问答节点，也不要改动板书",
    "新增一个问答节点。不要改动板书和问答",
    "新增一个问答节点。请勿更改这份文档及节点",
    "不要执行新增一个问答节点，板书不用修改",
    "请勿更改这份文档，只讨论新增一个问答节点",
    "只分析‘新增一个问答节点’，不要更改这份文档",
    "请解释“新增一个问答节点”的含义。板书不用修改",
    "新增一个问答节点。不要改动板书，也不要执行新增操作",
])
def test_denying_board_changes_never_grants_node_edits(text):
    request = ChatRequest(message=text, allow_multi_node_edit=True)
    decision = TurnDecision(intent="learning_need", reason="veto", arrangement="add",
                            arrangement_quote="新增一个问答节点")
    assert not authorization(request, decision, single_target=0)
