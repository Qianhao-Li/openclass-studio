"""Automatic multi-call lesson jobs. The model scripts only provide candidate content."""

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


def _plan(n, changed=(), size=10):
    return (
        "plan_lesson",
        dict(
            topics=["Definitions", "Working examples", "Practice"],
            additions=n,
            revisions=list(changed),
            per_batch=size,
        ),
    )


def _append(start, n, board=False):
    return (
        "arrange_dialogue",
        dict(
            steps=[
                dict(
                    prompt=f"Question {i}",
                    answer=f"Answer {i}",
                    board_goal=f"Line {i}" if board and i == start else "",
                )
                for i in range(start, start + n)
            ]
        ),
    )


def _accept():
    return ("review_lesson", dict(verdict="accept"))


def test_121_turns_then_revise_51_and_add_in_the_same_operation(pair, monkeypatch):
    c, initial, _ = _scope(pair)
    actions = [_plan(121)] + [_append(i, min(10, 122 - i)) for i in range(1, 122, 10)] + [_accept()]
    response, teacher, req = _run(pair, monkeypatch, actions, "新增121组问答", "add", "large-121")
    first = _scope(pair)[1]
    assert response.lesson_arranged and first.revision != initial.revision
    assert [n.user_message for n in _path(pair) if n.kind == "M"] == [f"Question {i}" for i in range(1, 122)]
    assert len(first.package.lessons[c.lesson_id].branches) == 1
    assert status("owner", c.lesson_id)["status"] == "completed"
    actions = [_plan(3, range(1, 52))]
    for i in range(1, 52, 10):
        actions.append(
            (
                "arrange_dialogue",
                dict(steps=[dict(replace=n, answer=f"Revised {n}") for n in range(i, min(i + 10, 52))]),
            )
        )
    actions.extend([_append(122, 3), _accept()])
    response, teacher, _ = _run(
        pair, monkeypatch, actions, "修改前51个对话节点并新增3组问答", "mixed", "large-mixed"
    )
    after = _scope(pair)[1]
    validate_ridoc_v3(after)
    assert len(after.package.lessons[c.lesson_id].branches) == 2
    assert all(after.nodes[k] == node for k, node in first.nodes.items())
    messages = [n for n in _path(pair) if n.kind == "M"]
    assert len(messages) == 124
    assert all(n.assistant_message == "Revised " + str(i) for i, n in enumerate(messages[:51], 1))
    assert [m.assistant_message for m in messages[51:]] == [f"Answer {i}" for i in range(52, 125)]
    assert teacher.payloads[1]["authorized_originals"][0]["number"] == 1
    review = teacher.payloads[-1]
    assert (review["original_turns"], review["planned_changes"]) == (121, 54)
    assert (review["course_size"], review["unchanged_turns"]) == (124, 70)
    assert "[final 51, revises original 51]" in review["scope"]["51"]
    assert "[final 122, new]" in review["scope"]["52"]
    assert "Answer 52" not in json.dumps(review["scope"])


def test_review_follows_insertion_positions_and_excludes_board_stages(pair, monkeypatch):
    from test_lesson_arrangement import _steps

    _run(pair, monkeypatch, _steps(), "新增两组问答并写板书", "add", "seed-layout", "写板书")
    monkeypatch.setenv("OPENCLASS_ARRANGEMENT_BATCH_SIZE", "2")
    actions = [
        _plan(3, size=2),
        (
            "arrange_dialogue",
            dict(steps=[dict(after=1, prompt="X", answer="Between"), dict(after=0, prompt="Y", answer="Before")]),
        ),
        _append(3, 1),
        _accept(),
    ]
    _, teacher, _ = _run(
        pair, monkeypatch, actions, "新增三组问答，分别在第一组后、开头和末尾", "add", "insert-layout"
    )
    review = teacher.payloads[-1]
    assert review["course_size"] == 5 and review["unchanged_turns"] == 2
    assert [n.user_message for n in _path(pair) if n.kind == "M"] == ["Y", "First", "X", "Second", "Question 3"]
    for change, final in enumerate([3, 1, 5], 1):
        assert f"[final {final}, new]" in review["scope"][str(change)]


def test_resume_after_interruption_reuses_dialogue_and_board_without_partial_history(pair, monkeypatch):
    c, initial, _ = _scope(pair)
    actions = [
        _plan(11, size=5),
        _append(1, 5, True),
        ("write_stages", dict(markdown=["Stage A"])),
        _append(6, 5, True),
    ]
    with pytest.raises(StopIteration):
        _run(pair, monkeypatch, actions, "新增11组问答并写板书", "add", "broken", "写板书")
    assert _scope(pair)[1].revision == initial.revision
    view = status("owner", c.lesson_id)
    assert (view["done"], view["batches"], view["board_steps"], view["status"]) == (10, 2, 1, "paused")
    assert status("owner", initial.package.lesson_order[1]) is None
    with pytest.raises(RidocV3ConflictError):
        _run(pair, monkeypatch, [], "/resume-lesson " + "a" * 32, "none", "incorrect")
    actions = [("write_stages", dict(markdown=["Stage B"])), _append(11, 1), _accept()]
    response, teacher, _ = _run(pair, monkeypatch, actions, "/resume-lesson " + view["id"], "none", "restart")
    assert response.lesson_arranged and teacher.payloads[0]["frozen"]["goals"] == ["Line 6"]
    a = _scope(pair)[1]
    assert len([n for n in _path(pair) if n.kind == "M"]) == 11
    doc = branch_replay(a, c.lesson_id)["document"].content_text
    assert doc.count("Stage A") == 1 and doc.count("Stage B") == 1
    with pytest.raises(RidocV3ConflictError):
        _run(pair, monkeypatch, [], "/resume-lesson " + view["id"], "none", "no-replay")


def test_pause_then_discard_is_scoped_and_final(pair, monkeypatch):
    c, a, _ = _scope(pair)
    base = lesson_jobs.Job.save

    def pause(job, stage):
        base(job, stage)
        if job.data["batches"] == 1:
            view = status("owner", c.lesson_id, Control(id=job.id, action="pause"))
            assert view["status"] == "pause"

    monkeypatch.setattr(lesson_jobs.Job, "save", pause)
    with pytest.raises(CodexTurnCancelledError):
        _run(pair, monkeypatch, [_plan(16), _append(1, 10)], "Add 16 dialogue turns", "add", "paused")
    view = status("owner", c.lesson_id)
    assert view["status"] == "paused" and view["done"] == 10
    with pytest.raises(RidocV3ConflictError):
        status("owner", a.package.lesson_order[1], Control(id=view["id"], action="discard"))
    assert not status("owner", c.lesson_id, Control(id=view["id"], action="discard"))
    assert not status("owner", c.lesson_id)
    assert _scope(pair)[1].revision == a.revision


def test_resume_rejects_changed_revision(pair, monkeypatch):
    c, a, _ = _scope(pair)
    with pytest.raises(StopIteration):
        _run(pair, monkeypatch, [_plan(15), _append(1, 10)], "新增15组问答", "add", "pause-before-conflict")
    pair[0].commit_turn(
        owner_user_id="owner",
        package_id=c.package_id,
        lesson_id=c.lesson_id,
        expected_revision=a.revision.value,
        transaction_id="other",
        user_message="One",
        assistant_message="Two",
    )
    with pytest.raises(RidocV3ConflictError):
        _run(pair, monkeypatch, [], "继续课程编排", "none", "conflict")
    assert _path(pair)[-1].assistant_message == "Two"


def test_skill_compiles_lecture_followups_closing_and_rechecks_repair(pair, monkeypatch):
    c, _, _ = _scope(pair)
    steps = [
        dict(prompt="计数", answer="每盒有五张卡片。", kind="lecture"),
        dict(prompt="两盒是多少张？", answer="两盒共九张。", basis="五张卡片"),
        dict(prompt="归纳", answer="按每盒数量和盒数相乘。", kind="summary"),
    ]
    actions = [
        _plan(3, size=2),
        ("arrange_dialogue", dict(steps=steps[:2])),
        ("arrange_dialogue", dict(steps=steps[2:])),
        ("review_lesson", dict(verdict="revise", fixes=[dict(index=2, answer="两盒共有十张卡片。")])),
        _accept(),
    ]
    result, teacher, _ = _run(
        pair, monkeypatch, actions, "用 openclass-course 生成一整节课，讲解计数", "add", "skill"
    )
    msgs = [n for n in _path(pair) if n.kind == "M"]
    assert result.lesson_arranged
    assert [n.assistant_source for n in msgs] == [
        "pi_authored_lecture",
        "pi_authored_followup",
        "pi_authored_summary",
    ]
    assert msgs[0].user_message == "01 · 计数" and msgs[-1].user_message == "本课小结"
    assert "十张" in msgs[1].assistant_message
    assert "十张" in json.dumps(teacher.payloads[-1], ensure_ascii=False)
    assert "openclass-course" == teacher.payloads[0]["skill"]


def test_repair_retries_only_the_invalid_increment(pair, monkeypatch):
    from openclass_core.services.board_change_review import BoardReviewIssue, BoardValidationError
    from openclass_core.services.teaching_agent import arrange_store

    original = arrange_store.review_board_change

    def fake_review(before, after, **opts):
        if "Unrendered" in after.content_text:
            raise BoardValidationError(after, [BoardReviewIssue("visible_latex", "formula needs correction")])
        return original(before, after, **opts)

    monkeypatch.setattr(arrange_store, "review_board_change", fake_review)
    steps = _append(1, 2, True)
    steps[1]["steps"][1]["board_goal"] = "Line 2"
    result, teacher, _ = _run(
        pair,
        monkeypatch,
        [
            steps,
            ("write_stages", dict(markdown=["Stage one", "Unrendered"])),
            ("write_stages", dict(markdown=["Corrected stage"])),
        ],
        "新增两组问答并写板书",
        "add",
        "recover-board",
        "写板书",
    )
    assert result.lesson_arranged
    assert teacher.payloads[-1]["frozen"]["goals"] == ["Line 2"]
    assert "formula" in teacher.payloads[-1]["frozen"]["validation_error"]["message"]
    c, a, _ = _scope(pair)
    text = branch_replay(a, c.lesson_id)["document"].content_text
    assert text.count("Stage one") == 1 and "Corrected stage" in text and "Unrendered" not in text


def test_abandoned_process_cannot_keep_the_lease_or_publish_part_of_a_course(pair, monkeypatch):
    import os
    import subprocess
    import sys
    from pathlib import Path

    c, a, _ = _scope(pair)
    with pytest.raises(StopIteration):
        _run(pair, monkeypatch, [_plan(11), _append(1, 10)], "新增11组问答", "add", "abort")
    path, scope = lesson_jobs._location(c.store, "owner", c.package_id, c.lesson_id)
    code = """import sys,os
from pathlib import Path
from openclass_core.services.teaching_agent.lesson_jobs import _lock,_database
p=Path(sys.argv[1])
f=_lock(p,sys.argv[2])
assert f is not None
with _database(p) as db:
    db.execute("UPDATE lesson_arrangement SET status='running' WHERE scope=?",(sys.argv[2],))
os._exit(37)
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    child = subprocess.run([sys.executable, "-B", "-c", code, str(path), scope], env=env, timeout=30)
    assert child.returncode == 37
    d = status("owner", c.lesson_id)
    assert d["status"] == "paused" and d["done"] == 10 and a.revision == _scope(pair)[1].revision
    _run(pair, monkeypatch, [_append(11, 1), _accept()], "继续课程编排", "none", "recover-after-process")
    assert len([n for n in _path(pair) if n.kind == "M"]) == 11


def test_skill_reads_only_explicitly_requested_board_passages(pair, monkeypatch):
    steps = [
        dict(prompt="Value", answer="The saved price is ten.", kind="lecture"),
        dict(prompt="Recap", answer="Apply this unit price.", kind="summary"),
    ]
    actions = [
        ("read_passage", dict(number=1)),
        ("deliver_candidate", dict(version=0, passages=[1])),
        _plan(2),
        ("arrange_dialogue", dict(steps=steps)),
        _accept(),
    ]
    result, teacher, _ = _run(
        pair, monkeypatch, actions, "根据当前板书用 openclass-course 生成一整节课", "add", "from-board"
    )
    assert result.lesson_arranged
    assert all("A price 10." in str(x["authorized_board_excerpts"]) for x in teacher.payloads[2:])
    assert all("B price 10." not in str(x) for x in teacher.payloads)


def test_skill_source_visibility_is_bound_to_the_saved_assignment(pair, monkeypatch):
    from types import SimpleNamespace

    from openclass_core.models import SourceQueryRef, SourceQueryScope
    from openclass_core.services.codex_app_server import CodexAppServerError
    from openclass_core.services.teaching_agent import lesson_materials

    scope = SourceQueryScope(
        mode="source", refs=[SourceQueryRef(source_ingestion_id="source", source_content_hash="b" * 64)]
    )
    req = ChatRequest(
        message="用 openclass-course 生成一整节课", allow_multi_node_edit=True, source_query_scope=scope
    )
    decision = TurnDecision(
        intent="learning_need", reason="sources", arrangement="add", arrangement_quote=req.message
    )
    assert authorization(req, decision) == "add"
    state = SimpleNamespace(data=dict(skill=True, message=req.message), save=lambda stage: None)
    with pytest.raises(CodexAppServerError):
        lesson_materials.resolve(state, req, None, None, None)
    assert state.data["source_scope"] == scope.model_dump(mode="json")
    assert not state.data["display"]
    assert lesson_materials.display_rule("不显示资料出处") == "hide"
    assert lesson_materials.display_rule("显示全部来源") == "show"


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


def test_51_board_stages_can_cross_multiple_batches(pair, monkeypatch):
    from openclass_core.services.teaching_agent import arrange_store

    # Rendering is independently covered with real Chromium on live lesson content.
    monkeypatch.setattr(arrange_store, "review_board_change", lambda before, after, **kw: after)
    actions = [_plan(51)]
    for i in range(1, 52, 10):
        ids = range(i, min(i + 10, 52))
        seq = [dict(prompt=f"Step {n}", answer=f"Result {n}", board_goal=f"Line {n}") for n in ids]
        actions.extend(
            [
                ("arrange_dialogue", dict(steps=seq)),
                ("write_stages", dict(markdown=[f"Line {n}." for n in ids])),
            ]
        )
    actions.append(_accept())
    _run(pair, monkeypatch, actions, "新增51组问答并逐步写板书", "add", "large-board", "逐步写板书")
    path = _path(pair)
    assert [n.kind for n in path] == ["C"] + ["M", "C"] * 51
    for i in range(1, 102, 2):
        assert path[i].transaction_id == path[i + 1].transaction_id
        assert path[i].document_ref == path[i + 1].before_document_ref
    c, a, _ = _scope(pair)
    assert "Line 51." in branch_replay(a, c.lesson_id)["document"].content_text


@pytest.mark.parametrize(
    "msg,expected",
    [
        ("每批写一到两条关键结论", (1, 2)),
        ("每批最多写2条板书", (0, 2)),
        ("每批新增3个板书节点", (3, 3)),
        ("每批写8组问答", None),
        ("写两条板书", None),
        ("每个回答不超过 65 字", None),
        ("每批写一篇讲稿", None),
        ("每组回答要配合板书", None),
        ("每批应解释三种方法", None),
    ],
)
def test_board_frequency_is_explicit_and_distinct_from_dialogue_count(msg, expected):
    from openclass_core.services.teaching_agent.long_plan import board_frequency

    assert board_frequency(msg) == expected


def test_retry_an_overfull_board_batch_without_an_extra_commit(pair, monkeypatch):
    c, initial, _ = _scope(pair)
    actions = [_plan(4, size=2)]
    for i in (1, 3):
        bad = _append(i, 2, True)
        bad[1]["steps"][1]["board_goal"] = "Excess"
        actions.extend([bad, _append(i, 2, True), ("write_stages", {"markdown": [f"Line {i}"]})])
    actions.append(_accept())
    monkeypatch.setenv("OPENCLASS_ARRANGEMENT_BATCH_SIZE", "2")
    resp, teacher, _ = _run(
        pair, monkeypatch, actions, "新增4组问答，每批写1条板书", "add", "quota", "写1条板书"
    )
    assert resp.lesson_arranged
    assert [n.kind for n in _path(pair)] == ["C", "M", "C", "M", "M", "C", "M"]
    assert any("board_goal_count" in str(p) for p in teacher.payloads)


def test_board_reviewer_keeps_the_original_stage_and_facts_during_targeted_repair(pair, monkeypatch):
    monkeypatch.setenv("OPENCLASS_ARRANGEMENT_BATCH_SIZE", "2")
    actions = [
        _plan(3, size=2),
        _append(1, 2, True),
        ("write_stages", dict(markdown=["The ticket costs 30 USD."])),
        _append(3, 1),
        (
            "review_lesson",
            dict(verdict="revise", fixes=[dict(index=1, board_goal="Correct the currency to EUR.")]),
        ),
        ("write_stages", dict(markdown=["The ticket costs 30 EUR."])),
        _accept(),
    ]
    resp, teacher, _ = _run(
        pair, monkeypatch, actions, "新增3组问答并写板书", "add", "stage-source", "写板书"
    )
    assert resp.lesson_arranged
    assert teacher.payloads[-2]["frozen"]["original_increments"] == ["The ticket costs 30 USD."]
    c, a, _ = _scope(pair)
    assert "30 EUR" in branch_replay(a, c.lesson_id)["document"].content_text

@pytest.mark.parametrize("message,has_content,allow_write,needs_board", [
    ("请逐段写入板书。老师围绕板书把每一步讲透。", False, True, False),
    ("请逐段写入板书。老师围绕板书把每一步讲透。", True, True, True),
    ("请逐段写入板书。老师围绕已有板书把每一步讲透。", False, True, True),
    ("请围绕板书把每一步讲透。", False, False, True),
    ("读取当前板书，再写入板书，围绕板书讲解。", False, True, True),
    ("请用资料生成板书，授课时围绕板书中的图来解释。", False, True, False),
    ("请用资料生成板书，授课时围绕板书中的图来解释。", True, True, True),
    ("参考这份板书，围绕板书中的图来解释。", False, True, True),
])
def test_selected_source_can_teach_its_own_new_board(monkeypatch, message, has_content, allow_write, needs_board):
    from types import SimpleNamespace
    from openclass_core.models import SourceQueryScope, SourceQueryRef
    from openclass_core.services import ridoc_workspace_store
    from openclass_core.services.lesson_factory import create_empty_lesson
    from openclass_core.services.rich_document import build_document
    from openclass_core.services.teaching_agent import lesson_materials, tasks
    from openclass_core.services.codex_app_server import CodexAppServerError

    lesson = create_empty_lesson("Demo")
    board = build_document(title=lesson.title, content_text="Saved diagram") if has_content else lesson.board_document
    monkeypatch.setattr(ridoc_workspace_store, "current_branch_document", lambda *a: board)
    scope = SourceQueryScope(mode="source", refs=[SourceQueryRef(source_ingestion_id="selected", source_content_hash="a"*64)])
    context = SimpleNamespace(lesson_id=lesson.id, package_id="test",owner_user_id="owner")
    data = dict(skill=True, action="add", board=allow_write, message=message,
                source_scope=scope.model_dump(mode="json"), display="show")
    job = SimpleNamespace(data=data,save=lambda stage: None,check=lambda: None,
                          turn=SimpleNamespace(context=context,archive=None))
    visits=[]
    def read(*args, **kwargs):
        visits.append("board")
        return {"passages":["Saved diagram"]} if has_content else None
    def original(**kwargs):
        assert kwargs["source_scope"] == scope and kwargs["require_complete"] and kwargs["frozen_scope"]
        visits.append("original")
        return lambda _:None
    monkeypatch.setattr(tasks, "investigate",read)
    monkeypatch.setattr(lesson_materials,"source_context_provider",original)
    with pytest.raises(CodexAppServerError):
        lesson_materials.resolve(job,None,None,None,None)
    assert visits == (["board", "original"] if has_content else ["board"] if needs_board else ["original"])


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

def _stage_writer(show, verified=True, goals=1):
    from types import SimpleNamespace
    from openclass_core.services.teaching_agent.arrange import BoardStages
    from openclass_core.services.rich_document import build_document

    job=SimpleNamespace(original=object() if verified else None, data={"display": "show" if show else "hide"})
    return BoardStages(SimpleNamespace(check=lambda:None,job=job), {"goals":["Observation"]*goals}, build_document(title="Read",content_text=""))


@pytest.mark.parametrize("show,verified,increment,ok",[
    (True, True, "Observation.[^1]\n\n[^1]: Lab, p. 1", True),
    (True, True, "Observation.[^1]", False),
    (True, True, "Observation.\n\n[^1]: Lab, p. 1", False),
    (True, True, "Observation.[^1]\n\n[^1]: Lab, p. 1\n[^1]: Lab, p. 2", False),
    (False, True, "Observation.[^1]\n\n[^1]: Lab, p. 1", False),
    (True, False, "Observation.[^1]\n\n[^1]: Lab, p. 1", False),
    (False, True, "An independent check.", True),
    (True, True, "![unsafe](example)", False),
])
def test_paired_stage_references_require_a_disclosed_original(show, verified, increment, ok):
    from openclass_core.services.teaching_agent.arrange import Stages
    writer = _stage_writer(show, verified)
    answer = writer.execute("write_stages",Stages(markdown=[increment]))
    assert bool(answer.get("accepted")) == ok
    assert (writer.submission is not None) == ok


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


def _slow_batch():
    import subprocess
    error = RuntimeError("Pi model request timed out after 600 seconds")
    error.__cause__ = subprocess.TimeoutExpired("pi", 600)
    return error


def _partial_lesson():
    from types import SimpleNamespace
    data = dict(size=5, skill=False, plan={"topics":[]}, action="add", message="Continue the lesson",
                steps=[dict(prompt=f"Part {i}",answer=f"Answer {i}",board_goal=f"Line {i}") for i in range(6)],
                boards={"0":"Verified line"}, total=11, board=True, batches=1)
    checkpoints = []
    return SimpleNamespace(turn=object(),check=lambda:None,data=data,checkpoints=checkpoints,
        save=lambda stage:checkpoints.append((stage,len(data["boards"]))))


def test_model_timeout_splits_only_missing_board_work(monkeypatch):
    from openclass_core.services.teaching_agent import long_lesson
    job = _partial_lesson()
    requests=[]
    def stages(turn,script,adapter,document,opts,**kw):
        group=[s.board_goal for s in script.steps]
        requests.append(group)
        if len(group)>2:
            raise _slow_batch()
        return dict(enumerate(group))
    monkeypatch.setattr(long_lesson,"stages",stages)
    long_lesson._boards(job,None,None,{"activity":None})
    assert requests[0]==[f"Line {i}" for i in range(1,6)]
    assert requests[1:]==[["Line 1","Line 2"],["Line 3","Line 4"],["Line 5"]]
    assert job.data["boards"]=={"0":"Verified line",**{str(i):f"Line {i}" for i in range(1,6)}}
    assert job.data["size"]==5 and job.data["batches"]==1
    assert job.checkpoints[-1]==("board",6)


def test_model_timeout_retains_accepted_dialogue_and_reduces_room(monkeypatch):
    from types import SimpleNamespace
    from copy import deepcopy
    from openclass_core.services.teaching_agent import long_lesson
    job = _partial_lesson()
    original=deepcopy(job.data["steps"])
    def fail(job,adapter,work):
        raise _slow_batch()
    monkeypatch.setattr(long_lesson,"generate",fail)
    long_lesson._dialogue(job,None,SimpleNamespace(action="add",context={},instruction=""),{})
    assert job.data["size"]==2 and job.data["steps"]==original
    assert job.data["total"]==11 and job.checkpoints[-1]==("dialogue",1)


@pytest.mark.parametrize("kind",["cancel","conflict","general","single","pause"])
def test_timeout_does_not_repeat_a_single_step_or_bypass_guards(monkeypatch,kind):
    from openclass_core.services.teaching_agent import long_lesson
    from openclass_core.services.codex_app_server import CodexTurnCancelledError
    from openclass_core.services.ridoc_v3 import RidocV3ConflictError
    job=_partial_lesson()
    if kind=="single":
        job.data["size"]=1
    calls=[]
    problem={"cancel":CodexTurnCancelledError("cancel"),"conflict":RidocV3ConflictError("conflict"),
             "general":RuntimeError("No original available")}.get(kind,_slow_batch())
    def fail(*args,**kw):
        calls.append(1)
        if kind=="pause":
            def stop():
                raise CodexTurnCancelledError("paused")
            job.check=stop
        raise problem
    monkeypatch.setattr(long_lesson,"stages",fail)
    with pytest.raises(CodexTurnCancelledError if kind=="pause" else type(problem)):
        long_lesson._boards(job,None,None,{"activity":None})
    assert calls==[1] and job.data["boards"]=={"0":"Verified line"}


def test_unresolved_window_resumes_in_parts_without_redrafting(pair, monkeypatch):
    from openclass_core.services.codex_app_server import CodexAppServerError

    c, initial, _ = _scope(pair)
    blocked = ("review_lesson", dict(verdict="unresolved", findings="Check example 10 against the worksheet."))
    actions = [_plan(12), _append(1, 10), _append(11, 2), blocked, _accept(), blocked]
    with pytest.raises(CodexAppServerError, match="7–12"):
        _run(pair, monkeypatch, actions, "Add 12 dialogue turns", "add", "review-hold")
    assert _scope(pair)[1].revision == initial.revision
    view = status("owner", c.lesson_id)
    assert (view["done"], view["status"]) == (12, "paused")
    actions = [_accept(), _accept()]
    result, teacher, _ = _run(pair, monkeypatch, actions, "/resume-lesson " + view["id"], "none", "review-retry")
    assert result.lesson_arranged
    assert [sorted(map(int, p["scope"])) for p in teacher.payloads] == [[7, 8, 9], [10, 11, 12]]
    assert all("Check example 10" in p["prior_review"]["findings"] for p in teacher.payloads)
    messages = [n for n in _path(pair) if n.kind == "M"]
    assert len(messages) == 12
    assert all("worksheet" not in n.assistant_message for n in messages)


@pytest.mark.parametrize("index", [1, 2])
def test_resume_recovers_one_fused_lecture_without_losing_the_other_stages(monkeypatch, index):
    from types import SimpleNamespace
    from openclass_core.services.teaching_agent import lesson_review
    from openclass_core.services.teaching_agent.arrange import Exchange

    def step(label, kind="lecture"):
        return Exchange(prompt=label, answer=f"Read {label} and check its assumptions.", board_goal=label, kind=kind)

    draft = dict(
        action="add", board=True, skill=True, total=3, language="en", batches=2,
        message="请编排三个主讲节点和最后一轮方法总结。",
        plan={"additions": 3, "revisions": []}, boards={"0": "Alpha", "1": "Beta", "2": "Gamma"},
        steps=[s.model_dump(mode="json") for s in (step("A"), step("B and C"), step("Closing", "summary"))],
        review_at=2, review_hold={"start": 1, "end": 3, "findings": "One combined step."},
    )
    saved = []
    job = SimpleNamespace(data=draft, check=lambda: None, save=saved.append)

    def split(job, adapter, editor):
        assert editor.context["required_lectures"] == 3
        editor.execute("read_passage", editor.tools["read_passage"][0](number=index + 1))
        model = editor.tools["arrange_dialogue"][0]
        right = step("C") if index == 1 else step("Summary", "summary")
        def request(a, b):
            return editor.execute("arrange_dialogue", model(number=index + 1, first=a, second=b))
        assert "error" in request(step("B").model_copy(update={"replace": 1}), right)
        assert "error" in request(step("B").model_copy(update={"board_goal": ""}), right)
        assert request(step("B"), right) == {"accepted": True}
        return editor.submission

    monkeypatch.setattr(lesson_review, "generate", split)
    lesson_review.restore_lecture_count(job, None, {})
    assert draft["plan"]["additions"] == draft["total"] == 4
    assert draft["boards"] == ({"0": "Alpha", "3": "Gamma"} if index == 1 else {"0": "Alpha", "1": "Beta"})
    assert [s["kind"] for s in draft["steps"]] == ["lecture"] * 3 + ["summary"]
    assert draft["steps"][0]["prompt"] == "A" and draft["review_at"] == index
    assert "review_hold" not in draft
    lesson_review.restore_lecture_count(job, None, {})
    assert saved == ["board"]


@pytest.mark.parametrize("change", [
    {"message": "请新增三轮教学对话，最后一轮总结。"},
    {"action": "revise"}, {"skill": False}, {"total": 4},
])
def test_ordinary_jobs_do_not_authorize_new_lectures(change, monkeypatch):
    from types import SimpleNamespace
    from openclass_core.services.teaching_agent import lesson_review
    draft = dict(action="add", skill=True, total=3, message="编排三个主讲节点和最后一轮方法总结。")
    draft.update(change)
    monkeypatch.setattr(lesson_review, "generate", lambda *a: pytest.fail("No split authorized"))
    lesson_review.restore_lecture_count(SimpleNamespace(data=draft), None, {})


def _large_repair(original=None, count=1):
    from types import SimpleNamespace
    from openclass_core.services.rich_document import build_document
    from openclass_core.services.teaching_agent.arrange import BoardStages

    source = "# Measurements\n\n" + "Stored observation.\n" * 160 + "Value 42.[^1]\n\n[^1]: Lab, p. 1"
    frozen = dict(goals=["Fix the measurement"] * count, original_increments=[original or source]*count)
    job = SimpleNamespace(original=object(), data=dict(display="show"))
    writer = BoardStages(SimpleNamespace(check=lambda: None, job=job), frozen, build_document(title="Read", content_text=""))
    return writer, source


def test_local_board_edit_preserves_the_frozen_increment_and_its_references():
    writer, source = _large_repair()
    submit = writer.tools["write_stages"][0]
    payload = submit(edits=[dict(old="Value 42.", new="Value 43."), dict(old="Measurements", new="Readings")])
    assert writer.execute("write_stages", payload) == {"accepted": True}
    assert writer.submission.markdown == [source.replace("42", "43").replace("Measurements", "Readings")]
    assert writer.context["frozen"]["original_increments"] == [source]
    for other in (_large_repair(count=2)[0], _large_repair("Short")[0]):
        assert "edits" not in other.tools["write_stages"][0].model_fields


@pytest.mark.parametrize("edits", [
    [("Stored observation.", "Repeated")], [("missing", "")], [("Value 42.", "Value 42.")],
    [("42.", "43."), ("Value 42", "Final")], [("42", "43"), ("43", "44")],
    [("[^1]: Lab, p. 1", "")], [("Value 42.", "![link](image)")], [("Value", "board-ui-script")],
])
def test_rejected_local_edits_leave_no_partial_submission(edits):
    writer, _ = _large_repair()
    submit = writer.tools["write_stages"][0]
    result = writer.execute("write_stages", submit(edits=[dict(old=a, new=b) for a, b in edits]))
    assert result.get("error") and writer.submission is None


def test_unsplittable_board_retry_has_a_scoped_budget_only_after_a_real_timeout(monkeypatch):
    import time
    from openclass_core.services.teaching_agent import long_lesson
    from openclass_core.services.ai_call_budget import AICallBudget, bind_ai_call_budget, current_ai_call_budget
    from openclass_core.services.pi_agent_runtime import _pi_request_timeout_seconds

    monkeypatch.delenv("OPENCLASS_PI_REQUEST_TIMEOUT_SECONDS", raising=False)
    job = _partial_lesson()
    job.data["steps"] = job.data["steps"][:2]
    calls = []

    def model(*args, **kw):
        calls.append(_pi_request_timeout_seconds())
        if len(calls) == 1:
            raise _slow_batch()
        return {0: "Accepted"}

    monkeypatch.setattr(long_lesson, "stages", model)
    with pytest.raises(RuntimeError):
        long_lesson._boards(job, None, None, {"activity": None})
    assert calls == [600]
    long_lesson._boards(job, None, None, {"activity": None})
    assert 1150 <= calls[1] <= 1200 and _pi_request_timeout_seconds() == 600
    assert job.data["boards"] == {"0": "Verified line", "1": "Accepted"}
    assert current_ai_call_budget() is None and "single_board_timeout" not in job.data
    old = AICallBudget(time.monotonic() + 21, 500, 4000)
    with bind_ai_call_budget(old):
        with long_lesson._board_budget({"board_timeouts": 1}, [1]):
            assert current_ai_call_budget() is old
    monkeypatch.setenv("OPENCLASS_PI_REQUEST_TIMEOUT_SECONDS", "120")
    with long_lesson._board_budget({"board_timeouts": 1}, [1]):
        assert _pi_request_timeout_seconds() == 120
    assert current_ai_call_budget() is None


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
    from openclass_core.services.teaching_agent.arrange import Stages, Dialogue, Script, Exchange
    author = _stage_writer(False, False)
    result = author.execute("write_stages", Stages(markdown=[graphic]))
    assert "error" in result and "OpenUI" in str(result) and author.submission is None
    step = Exchange(prompt="Review", kind="lecture", answer=graphic)
    assert "OpenUI" in str(Dialogue.validate_script(type("Context", (), dict(rows=[], action="add", batch_check=lambda _: None))(), Script(steps=[step])))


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
    from openclass_core.services.teaching_agent.arrange import Stages
    assert _stage_writer(False, False).execute("write_stages", Stages(markdown=[plain])) == {"accepted": True}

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


def test_render_failure_in_a_long_stage_patches_only_one_anchor_and_replays(pair, monkeypatch):
    from openclass_core.services.board_change_review import BoardReviewIssue, BoardValidationError
    from openclass_core.services.teaching_agent import arrange_store

    original = arrange_store.review_board_change
    source = "## Original facts\n\n" + ("Keep these options and the preceding proof.\n\n" * 52) + "Broken notation."
    def inspect(before, after, **kw):
        if "Broken notation." in after.content_text:
            raise BoardValidationError(after, [BoardReviewIssue(
                "visible_latex", "raw math", "Broken notation.", len(after.content_json["content"])-1)])
        return original(before, after, **kw)

    monkeypatch.setattr(arrange_store, "review_board_change", inspect)
    plan = _append(1, 2, True)
    plan[1]["steps"][1]["board_goal"] = "Derivation"
    actions = [plan, ("write_stages", dict(markdown=["Earlier theorem", source])),
               ("write_stages", dict(edits=[dict(old="Broken notation.", new="Correct notation.")]))]
    result, teacher, _ = _run(pair, monkeypatch, actions, "新增两组问答并写板书", "add", "local-retry", "写板书")
    assert result.lesson_arranged
    frozen = teacher.payloads[-1]["frozen"]
    assert frozen["original_increments"] == [source]
    assert "draft" not in frozen["validation_error"]
    assert frozen["validation_error"]["issues"][0]["excerpt"] == "Broken notation."
    c, a, _ = _scope(pair)
    text = branch_replay(a, c.lesson_id)["document"].content_text
    assert text.count("Earlier theorem") == 1 and text.count("Keep these options") == 52
    assert text.count("Correct notation.") == 1 and "Broken notation." not in text


def test_single_large_handoff_contains_all_problem_conditions():
    from openclass_core.services.teaching_agent.arrange import Exchange
    facts = "Conditions, choices and all subquestions. " * 55
    step = Exchange(prompt="Topic", answer="Detailed reasoning.", board_goal=facts)
    assert step.board_goal == facts


def test_scoped_batches_keep_full_originals_for_planning_review_and_resumption(monkeypatch):
    from types import SimpleNamespace as NS
    from openclass_core.services.teaching_agent import lesson_materials as materials
    from openclass_core.services.teaching_agent.long_plan import Outline
    from openclass_core.services import original_delivery_group

    def batch(keys):
        return NS(evidence_items=[NS(id=key) for key in keys])

    whole = batch("abcde")
    plan = Outline(topics=["First", "Second"], additions=3, units=[
        {"step": 1, "evidence": [1, 3, 4], "independent": True},
        {"step": 2, "evidence": [2, 4, 5], "independent": True},
    ])
    job = NS(original=whole, data=dict(action="add", skill=True, boards={}, plan=plan.model_dump()))
    monkeypatch.setattr(original_delivery_group, "_subset",
                        lambda full, selected: batch([e.id for e in full.evidence_items if e.id in selected]))
    materials.bind_units(job)
    assert materials.batch_for(job, None) is whole
    assert [e.id for e in materials.batch_for(job, [0]).evidence_items] == list("acd")
    assert [e.id for e in materials.batch_for(job, [1]).evidence_items] == list("bde")
    assert materials.batch_for(job, [2]) is whole  # closing
    assert materials.batch_for(job, [0, 1]) is whole
    job.original = batch("bcdea")
    assert materials.batch_for(job, [0]) is job.original
    for bad in ([0], [6], [1, 1], []):
        job.original = whole
        job.data["plan"]["units"][0]["evidence"] = bad
        materials.bind_units(job)
        assert materials.batch_for(job, [0]) is whole and not job.data.get("unit_map")


@pytest.mark.parametrize("fails", [None, "board", "dialogue"])
def test_independent_overlap_is_isolated_and_checkpoints_ok_peer(monkeypatch, fails):
    from types import SimpleNamespace as NS
    from contextvars import ContextVar
    from threading import Barrier, get_ident
    from openclass_core.services.teaching_agent import lesson_pipeline, lesson_materials

    owner = get_ident()
    scope = ContextVar("scope")
    scope.set("only-this-lesson")
    saves = []
    state = dict(action="add", board=True, skill=True, total=3, size=1, batches=1, boards={},
                 plan=dict(additions=3, revisions=[], units=[
                     dict(step=i, evidence=[i], independent=True) for i in (1, 2)]),
                 steps=[dict(kind="lecture", prompt="first", answer="complete", board_goal="A")])
    def save(stage):
        assert owner == get_ident()
        saves.append((stage, len(state["steps"]), len(state["boards"])))
    job = NS(data=state, original=NS(evidence_items=[NS(id="p1"), NS(id="p2")]),
             check=lambda: None, save=save, turn=NS(context=NS(owner_user_id="teacher"), work_keys=set()))
    lesson_materials.bind_units(job)
    assert lesson_pipeline.can_overlap(job)
    state["steps"][0]["kind"] = "followup"
    assert not lesson_pipeline.can_overlap(job)
    state["steps"][0]["kind"] = "lecture"
    barrier = Barrier(2, timeout=3)
    def create(part, task):
        assert part.turn.job is part and part.data is not state
        assert scope.get() == "only-this-lesson"
        barrier.wait()
        if fails == task:
            raise RuntimeError("interrupted " + task)
        if task == "board":
            part.data["boards"]["0"] = "First complete proof"
            part.data["stage_figures"] = {"0":{"title":"drawing"}}
        else:
            part.data["steps"].append(dict(kind="lecture", prompt="second", answer="proof", board_goal="B"))
            part.data["batches"] += 1
        part.save(task)
    def launch():
        assert lesson_pipeline.overlap(job, lambda part: create(part, "board"),
                                       lambda part: create(part, "dialogue"))
    if fails:
        with pytest.raises(RuntimeError, match="interrupted"):
            launch()
    else:
        launch()
    assert saves[0] == ("board", 1, 0)
    assert len(saves) == (2 if fails else 3)
    assert len(state["steps"]) == state["batches"] == (1 if fails == "dialogue" else 2)
    assert state["boards"] == ({} if fails == "board" else {"0":"First complete proof"})
    if fails != "board":
        assert state["stage_figures"]["0"]["title"] == "drawing"
    assert not lesson_pipeline.can_overlap(job)


def test_direct_board_contract_has_no_nested_json_tool_envelope():
    from types import SimpleNamespace as NS
    from openclass_core.services.teaching_agent import runner
    from openclass_core.services.teaching_agent.arrange import Stages
    work = _stage_writer(False, False)
    class Provider:
        native_teaching = True
        def parse_structured(self, **kw):
            assert kw["schema"] is Stages
            assert "tools" not in json.loads(kw["user_prompt"])
            return NS(output_parsed=Stages(markdown=["Proof with $x^2$ and all answer options."]))
    result = runner.run(Provider(), work, original_input={"evidence":[]})
    assert len(result.markdown) == 1 and work.provider_calls == 1 and work.calls == ["write_stages"]


def test_recheck_uses_exact_content_and_read_dependencies_and_rechecks_closing(monkeypatch):
    from types import SimpleNamespace as NS
    from openclass_core.services.teaching_agent import lesson_review as module
    steps = [dict(prompt=f"Topic {i}", answer="Proof", basis="", kind="summary" if i == 4 else "lecture",
                  replace=0, board_goal="Explain fully") for i in range(5)]
    data = dict(steps=steps, boards={str(i): "proof " * 1850 for i in range(5)},
                plan={}, message="teach", skill=False)
    job = NS(check=lambda: None, data=data, save=lambda x: None)
    monkeypatch.setattr(module, "_layout", lambda *a: (list(range(5)), {}))
    calls = []
    def answer(job, adapter, editor):
        step = next(iter(editor.context["scope"]))
        calls.append(step)
        if step == 4:
            editor.read[1] = {0:"proof"}
        return module.Verdict(verdict="accept")
    monkeypatch.setattr(module, "generate", answer)
    assert module.review(job, None, {}, [])
    assert calls == [1, 2, 3, 4, 5]
    # Correct a late formula. Adjacent unchanged projections may be reused;
    # an explicit downstream reader and the global summary need fresh review.
    calls.clear()
    data["boards"]["0"] += "Corrected conclusion"
    data["review_at"] = 0
    assert module.review(job, None, {}, [])
    assert calls == [1, 4, 5]
    calls.clear()
    data["review_at"] = 0
    data["steps"][0]["answer"] = "New first premise"
    assert module.review(job, None, {}, [])
    assert calls == [1, 2, 3, 4, 5]


def test_validation_diagnostic_names_only_the_incorrect_field():
    work = _stage_writer(False, False)
    result = work.act("write_stages", {"markdown": ["valid", {"secret": "private value"}]})
    assert result["error"] == "invalid_arguments"
    assert result["fields"][0]["field"] == "markdown.1"
    assert "private value" not in str(result)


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


def test_parallel_lesson_preserves_all_21_tasks_originals_answers_and_replay(pair, monkeypatch):
    """Signed evidence, real review scopes and persistence, scripted provider."""
    import hashlib
    import threading
    from types import SimpleNamespace
    from openclass_core.models import RetrievalEvidence
    from openclass_core.services.source_content_contract import SourceReadResult, issue_read_receipt
    from openclass_core.services.original_source_delivery import original_batch, validate_original_source_call
    from openclass_core.services.teaching_agent import lesson_materials
    from openclass_core.services.teaching_agent.arrange import IndexedLectureBatch, LectureBatch, Stages
    from openclass_core.services.teaching_agent.runner import Step
    from test_teaching_workspace import Script

    _, package = pair
    groups = [range(1, 6), range(6, 11), range(11, 18), range(18, 22)]
    originals = [f"Question {i}: find {i}+1. Choices A, B. Correct result {i+1}." for i in range(1, 22)]
    originals += ["Notes on section " + str(i) for i in range(1, 6)]
    file_hash = hashlib.sha256("\n".join(originals).encode()).hexdigest()
    scope = dict(kind="text_lines", start=1, end=len(originals))
    evidence = []
    for i, raw in enumerate(originals, 1):
        meta = dict(source_version="v1", source_content_hash=file_hash, input_kind="text",
                    source_range=dict(kind="text_lines", start=i, end=i), source_read_request=scope,
                    provenance={"input_method":"original_native_object"},
                    content_unit_sha256=hashlib.sha256(raw.encode()).hexdigest())
        evidence.append(RetrievalEvidence(id="unit_" + str(i), source_ingestion_id="sheet",
            source_title="Classwork", expanded_text=raw, excerpt="", metadata=meta))
    receipt = issue_read_receipt(items=evidence, owner_user_id="owner", package_id=package.id,
        source_id="sheet", source_version="v1", content_hash=file_hash, source_range=scope,
        authorized_range=scope, authorization="explicit", grant_id="test", role="original_source_delivery")
    original = original_batch(SourceReadResult(evidence_items=evidence, image_inputs=[], image_manifest=[],
        receipt=receipt, complete=True), owner_user_id="owner", package_id=package.id)

    def load(job, *args):
        job.original = original
        job.data["display"] = "hide"

    monkeypatch.setattr(lesson_materials, "resolve", load)
    gate = threading.Barrier(2, timeout=6)
    totals = []
    def model(self, **args):
        prompt = json.loads(args["user_prompt"])
        validate_original_source_call(user_prompt=args["user_prompt"], source_delivery=args["source_delivery"])
        ids = [row["id"] for row in prompt["verified_input"]["evidence"]]
        totals.append(len(ids))
        if args["schema"] is Stages:
            group = int(prompt["frozen"]["goals"][0].split()[-1])
            assert len(prompt["frozen"]["goals"]) == 1 and "tools" not in prompt
            assert ids == [f"unit_{i}" for i in groups[group-1]] + [f"unit_{21+group}"]
            if group == 1:
                gate.wait()
            md = "\n\n".join(originals[i-1] + " We add one, so $" + f"{i}+1={i+1}$." for i in groups[group-1])
            result = Stages(markdown=[md])
        else:
            assert args["schema"] in (Step, LectureBatch, IndexedLectureBatch)
            tools = {x["name"] for x in prompt.get("tools", [])}
            if "plan_lesson" in tools:
                assert len(ids) == 26
                name, params = _plan(5, size=1)
                params["units"] = [dict(step=j, evidence=[*numbers, 21+j], independent=True)
                                   for j, numbers in enumerate(groups, 1)]
            elif args["schema"] in (LectureBatch, IndexedLectureBatch):
                assert "tools" not in prompt
                i = prompt["next_step"]
                assert args["schema"] is (LectureBatch if i == 5 else IndexedLectureBatch)
                if i == 2:
                    gate.wait()
                if i == 5:
                    assert len(ids) == 26 and len(prompt["recent_board"]) == 2
                    data = dict(prompt="Summary", kind="summary", answer="Check each sum by subtracting one.")
                else:
                    assert ids == [f"unit_{n}" for n in groups[i-1]] + [f"unit_{21+i}"]
                    data = dict(prompt=f"Example {i}", kind="lecture", answer=f"Section {i} compares adjacent values.",
                                board_items=[dict(location=f"Write all exercises from section {i}")])
                name, params = "arrange_dialogue", {"steps":[data]}
            else:
                assert "review_lesson" in tools and len(ids) == 26
                assert "Correct result 22" in json.dumps(prompt["scope"])
                name, params = _accept()
            result = (args["schema"](**params) if name == "arrange_dialogue"
                      else Step(tool=name, arguments_json=json.dumps(params)))
        return SimpleNamespace(output_parsed=result, activity=[])
    monkeypatch.setattr(Script, "parse_structured", model)
    monkeypatch.setattr(Script, "native_teaching", True, raising=False)
    result, _, _ = _run(pair, monkeypatch, [], "用 openclass-course 生成一整节课，新增四个主讲节点和最后一轮方法总结。同步写板书。",
                        "add", "pipelined-lesson", "同步写板书")
    assert result.lesson_arranged and sorted(totals) == sorted([26]*3 + [6,6,8,5]*2)
    c, archive, _ = _scope(pair)
    validate_ridoc_v3(archive)
    text = branch_replay(archive, c.lesson_id)["document"].content_text
    assert all(text.count(item) == 1 for item in originals[:21])
    positions = [text.index(item) for item in originals[:21]]
    assert positions == sorted(positions)
    assert [node.kind for node in _path(pair)][-9:] == list("MCMCMCMCM")


def test_source_lecture_keeps_math_tools_and_does_not_transcribe_the_board_twice(pair):
    from types import SimpleNamespace
    from openclass_core.services.teaching_agent import runner
    from openclass_core.services.teaching_agent.arrange import LectureBatch, Dialogue
    from openclass_core.services.teaching_agent.checkpoints import Turn
    from openclass_core.services.chat.prompts.board_roles import BOARD_ROLE

    turn = Turn(*_scope(pair))
    work = Dialogue(turn, "add", True)
    work.batch_check = lambda plan: "exactly one lecture" if len(plan.steps) != 1 else None
    calls = []
    class Provider:
        native_teaching = True
        def parse_structured(self, **kw):
            assert kw["schema"] is LectureBatch
            assert "arguments_json" not in kw["user_prompt"]
            assert "hand off the entire problem" not in kw["system_prompt"]
            assert "complete reader-facing exercise" in kw["system_prompt"]
            calls.append(json.loads(kw["user_prompt"]))
            if len(calls)==1:
                return SimpleNamespace(output_parsed=LectureBatch(calculations=[dict(expression="2+3")]))
            assert "5" in str(calls[-1]["observations"])
            return SimpleNamespace(output_parsed=LectureBatch(steps=[dict(
                kind="lecture", prompt="Adding vectors", answer="Why does $2+3=5$ hold?",
                board_goal="Give the complete first task and proof using the verified original.")]))
    result = runner.run(Provider(), work, original_input={"evidence": [{"id":"one"}]})
    assert work.calls == ["calculate","arrange_dialogue"]
    assert result.steps[0].answer == "Why does $2+3=5$ hold?"
    assert "self-contained problem statement" in BOARD_ROLE and "subquestion" in BOARD_ROLE
    assert "hand off the entire problem" in work.instruction


def test_source_lecture_still_rejects_incomplete_or_unrequested_work(pair):
    from types import SimpleNamespace
    from openclass_core.services.teaching_agent import runner
    from openclass_core.services.teaching_agent.arrange import LectureBatch, Dialogue
    from openclass_core.services.teaching_agent.checkpoints import Turn
    work = Dialogue(Turn(*_scope(pair)), "add", False)
    work.batch_check = lambda plan: "no_board_permission" if any(s.board_goal for s in plan.steps) else None
    attempts = []
    class Provider:
        native_teaching=True
        def parse_structured(self, **kw):
            attempts.append(json.loads(kw["user_prompt"]))
            step=dict(kind="lecture",prompt="Exercise",answer="Actual explanation.")
            if len(attempts)==1:
                step["board_goal"]="New board"
            else:
                assert "no_board_permission" in str(attempts[-1]["observations"])
            return SimpleNamespace(output_parsed=LectureBatch(steps=[step]))
    result=runner.run(Provider(),work,original_input={"evidence":[{"id":"one"}]})
    assert len(attempts)==2 and not result.steps[0].board_goal


def test_indexed_lecture_handoff_is_only_locations_and_specific_constraints(pair, monkeypatch):
    from types import SimpleNamespace
    from openclass_core.services.teaching_agent import runner, long_lesson
    from openclass_core.services.teaching_agent.arrange import Dialogue, IndexedLectureBatch
    from openclass_core.services.teaching_agent.checkpoints import Turn

    answer = "The unequal group widths make a difference. " * 160
    material = {"evidence":[{"id":"stem", "text":"The complete statement. " * 600},{"id":"solution"}]}
    old_goal = "a previously transcribed board " * 300
    original = dict(kind="lecture",prompt="Previous topic",answer="Past lesson",board_goal=old_goal)
    data = dict(steps=[original], plan=dict(topics=["first","statistics"],additions=2,revisions=[]),
                action="add", total=2, size=1, board=True, skill=False, batches=1, boards={"0":"First board"},
                message="Explain 17; give all problems 11 through 17 with complete proofs and sources.")
    job = SimpleNamespace(data=data, check=lambda:None, save=lambda phase:None)
    work = Dialogue(Turn(*_scope(pair)), "add", True)
    seen = []
    class Provider:
        native_teaching=True
        def parse_structured(self, **kw):
            assert kw["schema"] is IndexedLectureBatch
            assert "board_goal" not in kw["system_prompt"]
            assert "board_items" in kw["system_prompt"]
            payload=json.loads(kw["user_prompt"])
            assert payload["verified_input"]==material and payload["goal"]==data["message"]
            assert old_goal not in kw["user_prompt"]
            assert payload["recent_steps"][0]["answer"]=="Past lesson"
            seen.append(payload)
            if len(seen)==1:
                return SimpleNamespace(output_parsed=IndexedLectureBatch(calculations=[dict(expression="40+60")]))
            assert "100" in str(payload["observations"])
            return SimpleNamespace(output_parsed=IndexedLectureBatch(steps=[dict(
                kind="lecture",prompt="Statistics",answer=answer,
                board_items=[dict(location="Q11–16 pp.3–4",requirements="Include all parts."),
                             dict(location="Q17 p.4, pp.15–16",requirements="Compare the three weighted variances.")])]))
    monkeypatch.setattr(long_lesson,"current_units",lambda j:{"1":{"independent":True}})
    monkeypatch.setattr(long_lesson,"generate",lambda j,a,w:runner.run(a,w,original_input=material))
    long_lesson._dialogue(job,Provider(),work,{})
    assert len(seen)==2 and data["steps"][0]["board_goal"]==old_goal
    result=data["steps"][1]
    assert result["answer"]==answer and "board_items" not in result
    goal=result["board_goal"]
    assert "Q11–16" in goal and "Q17" in goal and "three weighted variances" in goal
    assert answer not in goal and len(goal)<400


def test_indexed_script_cannot_embed_whole_board_or_mutate_history():
    from pydantic import ValidationError
    from openclass_core.services.teaching_agent.arrange import IndexedLectureBatch
    sample=dict(kind="lecture",prompt="A",answer="Reasoning")
    with pytest.raises(ValidationError):
        IndexedLectureBatch(steps=[dict(sample,board_goal="x"*10627)])
    with pytest.raises(ValidationError):
        IndexedLectureBatch(steps=[dict(sample,board_items=[dict(location="x"*10627)])])
    parsed=IndexedLectureBatch(steps=[dict(sample,board_items=[])])
    assert parsed.arguments()["steps"][0]["board_goal"]==""
