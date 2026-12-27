"""Course previews, checkpoint identity, rollback and linked RIDOC history."""
from types import SimpleNamespace as Obj
import json
import re

import pytest

from openclass_core.models import ChatRequest, CoursePackage, TurnDecision, AIModelSelection
from openclass_core.services import chat_service, workspace_state
from openclass_core.services.course_store import SqliteCourseStore
from openclass_core.services.lesson_factory import create_empty_lesson
from openclass_core.services.rich_document import build_document
from openclass_core.services.ridoc_workspace_store import RidocWorkspaceStore, current_branch_document
from openclass_core.services.ridoc_v3 import RidocV3ConflictError, validate_ridoc_v3
from openclass_core.services.teaching_agent.checkpoints import Turn, bind_turn
from openclass_core.services.teaching_agent.course import Proposal, CourseWorkspace, bind_edits, course_index
from openclass_core.services.teaching_agent.course_turn import command
from openclass_core.services.teaching_agent.workspace import Workspace
from openclass_core.services.teaching_agent.runner import Step
from test_teaching_workspace import Script


@pytest.fixture
def pair(tmp_path, monkeypatch):
    path=tmp_path/"index.sqlite3"
    store=RidocWorkspaceStore(tmp_path/"courses",path)
    lessons=[]
    for label in ["A","B"]:
        lesson=create_empty_lesson(label)
        lesson.board_document=build_document(title=label,document_id=lesson.board_document.id,
            content_text=label+" price 10.")
        lesson.history_graph.commits[0].snapshot=lesson.board_document.model_copy(deep=True)
        lessons.append(lesson)
    package=CoursePackage(title="Paired",summary="",lessons=lessons,active_lesson_id=lessons[0].id,
        open_lesson_ids=[lessons[0].id],workspace_tab_order=[lessons[0].id],storage_kind="ridoc",package_kind="course")
    store.create_from_package("owner",package)
    monkeypatch.setenv("OPENCLASS_COURSE_STORE_MODE","ridoc_required")
    monkeypatch.setattr(workspace_state,"RIDOC_WORKSPACE_STORE",store)
    monkeypatch.setattr(workspace_state,"STORE",SqliteCourseStore(path,legacy_json_path=None))
    return store,package


def _scope(pair):
    store,p=pair
    a=store.load_archive("owner",package_id=p.id)
    ctx=Obj(store=store,owner_user_id="owner",package_id=p.id,lesson_id=p.lessons[0].id,assert_current=lambda:None)
    req=ChatRequest(message="Correct",session_id="paired",input_event_id="msg1",turn_id="turn1",expected_ridoc_revision=a.revision.value)
    return ctx,a,req


def _edits():
    return [{"number":i,"before":"10","after":"12"} for i in (1,2)]


def test_scope_never_edits_a_search_hit(pair):
    work=CourseWorkspace(Turn(*_scope(pair)), "Correct",editing=True)
    assert work.act("propose_changes",{"changes":_edits()})["error"]=="read_the_actual_target"
    work.act("read_passages",{"items":[{"number":1},{"number":2}]})
    assert work.act("propose_changes",{"changes":_edits()})["preview_ready"]


@pytest.mark.parametrize("fail",[False,True])
def test_atomic_companion_write(pair,fail):
    c,a,r=_scope(pair)
    with bind_turn(c,a,r) as turn:
        rows,docs=course_index(turn)
        changes,_=bind_edits(Proposal(changes=_edits()),rows,docs)
        main=changes.pop(c.lesson_id)
        turn.additional=changes
        if fail:
            # A concurrent revision must win, with neither candidate applied.
            c.store.commit_document(owner_user_id="owner",package_id=c.package_id,lesson_id=c.lesson_id,
                expected_revision=turn.revision,transaction_id="earlier",document=build_document(
                    title="A",document_id=main.id,content_text="Manual override."))
        def save():
            c.store.commit_turn(owner_user_id="owner",package_id=c.package_id,lesson_id=c.lesson_id,
                expected_revision=turn.revision, transaction_id=r.turn_id,user_message="Confirm",
                assistant_message="Applied",document=main)
        if fail:
            with pytest.raises(RidocV3ConflictError):
                save()
        else:
            save()
            save()
    current=_scope(pair)[1]
    validate_ridoc_v3(current)
    boards=[current_branch_document(current,k).content_text for k in current.package.lesson_order]
    if fail:
        assert boards==["Manual override.","B price 10."]
    else:
        assert boards==["A price 12.","B price 12."]
        assert [len(current.package.lessons[k].node_order) for k in current.package.lesson_order]==[3,2]


def test_restore_only_same_task(pair):
    c,a,r=_scope(pair)
    def load(ctx,request):
        turn=Turn(ctx,a,request)
        w=Workspace(goal="A",target="A",draft="old")
        turn.checkpoint(w,"task")
        return w
    w=load(c,r)
    w.act("apply_patch",{"before":"old","after":"new","version":0})
    assert load(c,r).text=="new"
    assert load(c,r.model_copy(update={"message":"different"})).text=="old"
    other=Obj(**{**vars(c),"owner_user_id":"other"})
    assert load(other,r).text=="old"


def test_course_commands_require_explicit_approval():
    gate=TurnDecision(intent="learning_need",reason="course",course_operation="course-edit",
                      course_evidence="both lessons",course_goal="Fix the rate")
    assert command(ChatRequest(message="Fix both lessons"),gate)==("course-edit","Fix the rate")
    for message in ("What is a course?","Discuss a possible future change"):
        assert command(ChatRequest(message=message),gate) is None
    assert command(ChatRequest(message="/course-edit change all"),gate.model_copy(update={"board_write_opt_out":True}))[0]=="course"
    assert command(ChatRequest(message="Quote /apply 1234567890abcd"),gate) is None


def test_full_course_proposal_and_confirmation(pair,monkeypatch):
    c,a,request=_scope(pair)
    model=AIModelSelection(provider="openai",model="gpt-6.3-astra",access_method="platform_credits")
    class Teacher(Script):
        def parse_structured(self, **kwargs):
            if kwargs["schema"] is TurnDecision:
                return Obj(output_parsed=TurnDecision(intent="learning_need",reason="course",
                    course_operation="course-edit",course_goal="Correct both prices"),activity=[])
            return super().parse_structured(**kwargs)
    teacher=Teacher([("read_passages",{"items":[{"number":1},{"number":2}]}),
                     ("propose_changes",{"changes":_edits()})])
    from openclass_core.services import chat_turn_gate
    monkeypatch.setattr(chat_turn_gate,"build_ai_execution_adapter",lambda *a,**kw:teacher)
    monkeypatch.setattr(chat_turn_gate,"resolve_text_model_selection",lambda *a,**kw:model)
    monkeypatch.setattr(chat_service,"maybe_generate_lesson_title",lambda *a,**kw:a[2])
    def send(text,txn,revision):
        return chat_service.process_chat_on_lesson(c.lesson_id,request.model_copy(update={
            "message":text,"input_event_id":"input-"+txn,"turn_id":txn,"expected_ridoc_revision":revision,
            "text_model":model}),user_id="owner")
    preview=send("/course-edit update both prices to 12","preview",a.revision.value)
    code=re.search(r"/apply [a-f0-9]{14}",preview.chatbot_message)[0]
    before=_scope(pair)[1]
    assert all("10" in current_branch_document(before,k).content_text for k in before.package.lesson_order)
    send(code,"ok",before.revision.value)
    after=_scope(pair)[1]
    assert all("12" in current_branch_document(after,k).content_text for k in after.package.lesson_order)
    assert [len(after.package.lessons[k].node_order) for k in after.package.lesson_order]==[4,2]


def test_receipt_cleanup_skips_bodies_at_capacity_and_keeps_newest_completions(monkeypatch):
    from contextlib import closing
    import sqlite3
    from openclass_core.services import course_store as store

    monkeypatch.setattr(store, "_CHAT_INPUT_EVENT_RETENTION_PER_USER", 2)
    prefix = store._chat_input_event_user_prefix("one")
    other = store._chat_input_event_user_prefix("two")
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE workspace_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

        def insert(key, stamp):
            value = json.dumps(dict(version=1, state="completed", completed_at=stamp, response={"body": "text"}))
            db.execute("INSERT INTO workspace_settings VALUES (?, ?)", (key, value))

        insert(prefix+"c", "2026-12-26")
        insert(prefix+"b", "2026-12-26")
        insert(other+"z", "2026-12-01")
        reads = []

        def trace(action, table, column, *_):
            if action == sqlite3.SQLITE_READ and table == "workspace_settings":
                reads.append(column)
            return sqlite3.SQLITE_OK

        db.set_authorizer(trace)
        store._prune_completed_chat_input_events(db, owner_user_id="one")
        db.set_authorizer(None)
        assert "value" not in reads

        insert(prefix+"a", "2026-12-27")
        insert(prefix+"d", "2026-12-01")
        db.executemany("INSERT INTO workspace_settings VALUES (?, ?)", [
            (prefix+"e", '{"version":1,"state":"running"}'),
            (prefix+"f", '{'),
            (prefix+"g", '{"version":2,"state":"completed"}'),
        ])
        store._prune_completed_chat_input_events(db, owner_user_id="one")
        assert {row["key"] for row in db.execute("SELECT key FROM workspace_settings")} == {
            other+"z", prefix+"a", prefix+"c", prefix+"e", prefix+"f", prefix+"g",
        }
