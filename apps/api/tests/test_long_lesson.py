"""Count, authorisation, historical checkpoint and board boundary regressions."""

import json

import pytest
from openclass_core.models import ChatRequest, TurnDecision
from openclass_core.services.codex_app_server import CodexTurnCancelledError
from openclass_core.services.ridoc_learning_sequence import branch_replay
from openclass_core.services.ridoc_v3 import RidocV3ConflictError, validate_ridoc_v3
from openclass_core.services.teaching_agent import lesson_jobs
from openclass_core.services.teaching_agent.arrange_intent import authorization, whole_lesson
from openclass_core.services.teaching_agent.lesson_jobs import Control, status
from openclass_core.services.teaching_agent.long_plan import counts
from test_course_work_v3 import _scope, pair
from test_lesson_arrangement import _path, _run


@pytest.mark.parametrize(
    "request_text,negative,question",
    [
        (
            "用 openclass-course 生成一整节课，讲解向量",
            "介绍 openclass-course 的用法",
            "可以用 openclass-course 生成一整节课吗？",
        ),
        (
            "按课程生成 Skill 制作一节课",
            "不要按课程生成 Skill 制作一节课",
            "请评价“按课程生成 Skill 制作一节课”",
        ),
        (
            "Create a complete lesson using openclass-course",
            "Do not create a complete lesson using openclass-course",
            "What is openclass-course?",
        ),
        ("请生成一整节课，主题是小数", "请生成一个小数练习", "我如何生成一整节课？"),
    ],
)
def test_whole_lesson_requires_explicit_authoring(request_text, negative, question):
    for message, expected in [(request_text, True), (negative, False), (question, False)]:
        decision = TurnDecision(
            intent="learning_need", reason="author", arrangement="add", arrangement_quote=message
        )
        req = ChatRequest(message=message, allow_multi_node_edit=True)
        assert whole_lesson(message) == expected
        assert bool(authorization(req, decision)) == expected
        assert not authorization(req.model_copy(update={"allow_multi_node_edit": False}), decision)


@pytest.mark.parametrize(
    "msg,expected",
    [
        ("请新增 121 组问答，每组 20 字", (121, None)),
        ("把前五十组回答都改写，再增加两组追问", (2, 50)),
        ("修改前 51 个对话节点，并新增 8 个问答节点", (8, 51)),
        ("Add 60 dialogue turns about room 101", (60, None)),
        ("Revise 55 answers and add 3 exchanges", (3, 55)),
        ("第 52 轮回答的结论有问题", (None, None)),
        ("按 100 元的售价写一节课", (None, None)),
        ("写 52 字说明三个概念", (None, None)),
    ],
)
def test_count_grounding(msg, expected):
    assert counts(msg) == expected


@pytest.mark.parametrize(
    "msg,action,rows,want",
    [
        ("改写第1到第52组问答", "revise", 78, (0, 52)),
        ("将第3到第55组回答依次修改，并补充十组追问", "mixed", 80, (10, 53)),
        ("Revise all 62 dialogue turns", "revise", 62, (0, 62)),
        ("修改所有问答", "revise", 52, (0, 52)),
        ("在第52轮后再新增3组对话", "add", 53, (3, 0)),
        ("给第50组问答算出35元的单价", "revise", 70, (0, None)),
        ("把第1个回答里的2到52换成实际区间", "revise", 80, (0, None)),
    ],
)
def test_numeric_ranges_are_not_standalone_positions_or_example_values(msg, action, rows, want):
    from openclass_core.services.teaching_agent.long_plan import targets

    assert targets(msg, action, rows) == want


@pytest.mark.parametrize("instruction,expected",[
    ("编排五个主讲节点和最后一轮总结",6),
    ("编排十个主讲节点和最后一轮方法总结",11),
    ("编排5个主讲和一个小结",6),
    ("编排5个主讲节点，最后一轮总结",5),
    ("一共5轮对话，含一轮小结",5),
    ("新增5轮问答和一段讲义",5),
    ("编排5个主讲节点和一轮总结练习",5),
    ("编排第20、21题各小问的主讲节点",None),
    ("编排3个主讲节点和一轮总结性讲解",3),
])
def test_additional_summary_counts_as_a_separate_turn(instruction, expected):
    from openclass_core.services.teaching_agent.long_plan import targets
    assert targets(instruction, "add",0) == (expected,0)

def test_repeated_stage_labels_preserve_each_distinct_source_and_old_document():
    from copy import deepcopy
    from openclass_core.services.rich_document import build_document
    from openclass_core.services.teaching_agent.arrange_store import _extend, _append_stage
    from openclass_core.services.board_citations import validate_board_citation_pairs

    base = build_document(title="Reference",content_text="Old.[^1]\n\n[^1]: Old, p. 3")
    original = deepcopy(base.content_json)
    added = []
    for i in [1,2]:
        part = build_document(title="Read",content_text=f"Part {i}.[^1]\n\n[^1]: Journal, p. {i}")
        _append_stage(added, part)
        saved = _extend(base,added)
        added[:] = deepcopy(saved.content_json["content"][len(original["content"]):])
        assert validate_board_citation_pairs(saved.content_text) is None
        assert all(saved.content_html.count('id="openclass-ref-'+str(k)+'"')==1 for k in range(1,i+2))
        for k in range(1,i+1):
            assert f"Part {k}.[^{k+1}]" in saved.content_text
            assert f"[^{k+1}]: Journal, p. {k}" in saved.content_text
    assert base.content_json == original
    assert saved.content_json['content'][:len(original['content'])] == original['content']


@pytest.mark.parametrize("graphic", [
    'root = Col([drawing, Slider($x,1,2,1)])\ndrawing = Svg([])',

    "最远位置\n.───────.\n O ●───────● A",
    "A  +-------+  B\n   |       |\n   +-------+",
    "⣠⠴● C\n     ⣠⠴⠚⠋  ╲\n D ●    A",
    "▼\n0━━1━━2━━3━━4",
    "x         *\n      *   |\n   *      |\n+------------> t",
    "年份 2023 ████\n年份 2024 ██████",
    "~~~text\nO    |    B\n └───●───┘\n~~~",
    r"$$\begin{array}{c}\hspace{1em}\bullet\hspace{2em}\rule{1em}{0.3pt}\hspace{2em}\circ\end{array}$$",
])
def test_figure_must_be_a_component_at_the_write_boundary(graphic):
    from openclass_core.services.teaching_agent.classroom_board import validate_text
    from openclass_core.services.teaching_agent.arrange import Dialogue, Script, Exchange
    assert "OpenUI" in validate_text(graphic)
    step = Exchange(prompt="Review", kind="lecture", answer=graphic)
    assert "OpenUI" in Dialogue.validate_script(None, Script(steps=[step]))


@pytest.mark.parametrize("plain", [
    "1. ____\n2. ____", "⠠⠓⠑⠇⠇⠕ ⠸⠺", "A --- B\n\nC --- D", "if (a === b) return true;",
    "x = 1.23\ny = 2.34",
    "| Name | Value |\n|------|-------|\n| A | 71 |", "（1）____， （2）____",
    r"$\begin{pmatrix}1&-1\\-1&1\end{pmatrix}$", r"$x\to y,\quad x\geq 0$",
    "1. -3, -2, -1\n2. +1, +2, +3", "x ∈ (1,5]，设 M = A ∪ B。",
    "The program prints a line.\n```python\nprint('-------')\n```",
    "n=1 时有一个解，n=2 时有两个解。", "A → B → C", "### 例题 3\n\n---\n\n$y=3x+1$"
])
def test_no_false_alarm_on_real_formulas_and_tables(plain):
    from openclass_core.services.teaching_agent.classroom_board import validate_text
    assert validate_text(plain) is None


def test_readable_preview_preserves_the_start_and_hides_internal_work():
    from openclass_core.services.teaching_agent.lesson_jobs import _progress
    import json
    data = dict(stage="board", total=7, steps=[
        dict(prompt=f"Question {i}", answer=f"Answer {i}", board_goal="private goal")
        for i in range(7)], boards={"0": "Given $x=1$", "1": "O ●────────● A", "2": "Second example"},
        stage_figures={"0":{"program":"Private program"}}, review_at=1)
    result = _progress(dict(id="test", revision="test", body=json.dumps(data)), "running")
    assert result["board_total"] == result["done"] == 7 and result["reviewed"] == 1
    assert [d["number"] for d in result["drafts"]] == [1, 3, 6, 7]
    assert result["drafts"][0]["board"] == "Given $x=1$"
    assert "private" not in str(result).lower() and "─" not in str(result)


def test_selected_source_explicit_batched_request_binds_the_actual_board_scope():
    from openclass_core.models import SourceQueryScope, SourceQueryRef
    from openclass_core.services.teaching_agent.arrange_intent import board_allowed
    from openclass_core.services.teaching_agent.lesson_materials import selected

    scope = SourceQueryScope(mode="source", refs=[SourceQueryRef(
        source_ingestion_id="selected", source_content_hash="a" * 64)])
    for good, bad, unrelated in [
        ("右侧板书按题号写全，分批新增 4 组问答，整卷不拆页。", "只查看资料，不要新增 4 组问答。", "讲讲这四题的联系。"),
        ("Add four dialogue turns and write the board in stages.", "Do not add four dialogue turns.", "Show four examples."),
    ]:
        for text, allowed in [(good, True), (bad, False), (unrelated, False)]:
            req = ChatRequest(message=text, allow_multi_node_edit=True, source_query_scope=scope)
            decision = TurnDecision(intent="learning_need", reason="batch", arrangement="add",
                                    arrangement_quote=text, arrangement_board_quote=text)
            assert selected(req)
            assert bool(authorization(req, decision)) == allowed
            assert not authorization(req.model_copy(update={"allow_multi_node_edit": False}), decision)
            assert not authorization(req, decision.model_copy(update={"arrangement_quote": "other"}))
            if allowed:
                assert board_allowed(req, decision)
                assert not board_allowed(req, decision.model_copy(update={"board_write_opt_out": True}))


def test_in_progress_reader_can_open_an_entire_earlier_draft_safely():
    from openclass_core.services.teaching_agent.lesson_jobs import _progress
    lesson = dict(steps=[dict(prompt=f"Question {i}", answer="A" * 2050, board_goal="private objective")
                         for i in range(10)], boards={"4": "proof " * 500 + "$x^2$", "9": "latest"},
                  pending_figures={"4":"draft"}, repair={"draft":"invisible"})
    row = dict(id="i",revision="v",body=json.dumps(lesson))
    result = _progress(row, "running", draft_step=5)
    assert len(result["drafts"]) == 1
    part = result["drafts"][0]
    assert part["number"] == 5 and part["answer"] == "A"*2050 and part["board"] == lesson["boards"]["4"]
    assert "private objective" not in str(result) and "invisible" not in str(result)
    assert not _progress(row, "running", draft_step=-1)["drafts"]
    assert not _progress(row, "running", draft_step=11)["drafts"]
