"""Concurrent, source-backed worksheet increments with serial review and commit."""
import json
import threading
from types import SimpleNamespace
from contextvars import ContextVar
import pytest
from test_course_work_v3 import pair

from openclass_core.services.teaching_agent import lesson_pool
from openclass_core.services.teaching_agent.lesson_sections import join_boards, assignments
from openclass_core.services.teaching_agent.lesson_materials import bind_units
from openclass_core.services.teaching_agent.long_plan import Outline


def _job(count=4):
    items=[SimpleNamespace(id=str(i)) for i in range(count)]
    plan=Outline(topics=["one", "two"], additions=count+1, units=[
        dict(step=i+1, independent=True, evidence=[i+1], parts=[
            dict(goal=f"Give the full task {i+1}",evidence=[i+1], focus=True)])
        for i in range(count)])
    d=dict(steps=[],boards={},plan=plan.model_dump(mode="json"),total=count+1,
           board=True,skill=True,message="Write a complete lesson and its board",action="add")
    job=SimpleNamespace(data=d, original=SimpleNamespace(evidence_items=items),
                        check=lambda:None,turn=SimpleNamespace(context=SimpleNamespace(owner_user_id="one")))
    bind_units(job)
    return job


def test_ordered_sources_and_citations():
    doc=join_boards(["Alpha[^1].\n\n[^1]: source A", "Beta[^1].\n\n[^1]: source B"])
    assert doc=="Alpha[^1].\n\nBeta[^2].\n\n[^1]: source A\n[^2]: source B"
    assert join_boards(["A $x_1$.", "B $x_2$."])=="A $x_1$.\n\nB $x_2$."
    job=_job()
    assert list(assignments(job))==list(range(4))
    job.original.evidence_items.reverse()
    assert not assignments(job)


@pytest.mark.parametrize("reason", ["dependent","edit","no_board","ambiguous","scope","order","handoff","repair"])
def test_no_implicit_split_or_scope_widening(reason):
    job=_job()
    d=job.data
    first=d["plan"]["units"][0]
    if reason=="dependent": first["independent"]=False
    if reason=="edit": d["action"]="revise"
    if reason=="no_board": d["board"]=False
    if reason=="ambiguous": first["parts"]*=2
    if reason=="scope": first["parts"][0]["evidence"]=[2]
    if reason=="order": d["plan"]["revisions"]=[1]
    if reason=="handoff": job.handoff={"passages":[]}
    if reason=="repair": d["repair"]={"index":0}
    bind_units(job)
    assert not assignments(job)


def test_bounded_parallelism_context_and_sole_writer(monkeypatch):
    monkeypatch.setenv("OPENCLASS_LESSON_CONCURRENCY","4")
    gate=threading.Barrier(4,timeout=5)
    owner=threading.get_ident()
    key=ContextVar("authority")
    key.set("confirmed")
    seen={}
    job=_job()
    pending=iter(range(8))
    def work(k):
        assert threading.get_ident()!=owner and key.get()=="confirmed"
        key.set(str(k))
        if k<4: gate.wait()
        if k==2: raise ValueError("bad fragment")
        return k*k
    def accept(k,v):
        assert threading.get_ident()==owner and k not in seen
        seen[k]=v
    with pytest.raises(ValueError,match="bad fragment"):
        lesson_pool.run(job,lambda:next(pending,None),work,accept)
    assert seen=={i:i*i for i in range(8) if i!=2}
    assert key.get()=="confirmed"
    assert not lesson_pool._active


def test_serial_switch_and_cancel(monkeypatch):
    monkeypatch.setenv("OPENCLASS_LESSON_CONCURRENCY","1")
    job=_job()
    saved=[]
    pending=iter(range(8))
    def check():
        if len(saved)==2:raise RuntimeError("cancelled")
    job.check=check
    with pytest.raises(RuntimeError,match="cancelled"):
        lesson_pool.run(job,lambda:next(pending,None),lambda k:k,lambda k,v:saved.append(v))
    assert saved==[0,1] and not lesson_pool._active

@pytest.mark.parametrize("workers,interrupt",[(1,False),(8,True)])
def test_split_source_21_items_resume_without_repeating_solved_items(pair,monkeypatch,workers,interrupt):
    from openclass_core.models import CoursePackage
    from openclass_core.services.lesson_factory import create_empty_lesson
    from openclass_core.services.ridoc_learning_sequence import branch_replay
    from openclass_core.services.ridoc_v3 import validate_ridoc_v3
    from openclass_core.services.teaching_agent.lesson_sections import Explanation
    from openclass_core.services.teaching_agent.lesson_jobs import status
    from test_lesson_arrangement import _run, _path
    from test_long_lesson import _plan, _accept
    import hashlib
    import threading
    from types import SimpleNamespace
    from openclass_core.models import RetrievalEvidence
    from openclass_core.services.source_content_contract import SourceReadResult, issue_read_receipt
    from openclass_core.services.original_source_delivery import original_batch, validate_original_source_call
    from openclass_core.services.teaching_agent import lesson_materials
    from openclass_core.services.teaching_agent.arrange import LectureBatch, Stages
    from openclass_core.services.teaching_agent.long_plan import Outline
    from test_teaching_workspace import Script
    store,_=pair
    blank=create_empty_lesson("Arithmetic")
    package=CoursePackage(title="Standalone",summary="",lessons=[blank],active_lesson_id=blank.id,
        open_lesson_ids=[blank.id],workspace_tab_order=[blank.id],storage_kind="ridoc",package_kind="course")
    store.create_from_package("owner",package)
    pair=(store,package)
    monkeypatch.setenv("OPENCLASS_LESSON_CONCURRENCY",str(workers))
    monkeypatch.setenv("OPENCLASS_LESSON_WORKERS","8")
    monkeypatch.setenv("OPENCLASS_LESSON_WORKERS_PER_ACCOUNT","8")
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
    gate=threading.Barrier(workers,timeout=9)
    calls=[]
    notes=[]
    failed=False
    def model(self,**args):
        nonlocal failed
        prompt=json.loads(args["user_prompt"])
        validate_original_source_call(user_prompt=args["user_prompt"],source_delivery=args["source_delivery"])
        ids=[row["id"] for row in prompt["verified_input"]["evidence"]]
        schema=args["schema"]
        if schema is Stages:
            frozen=prompt["frozen"]
            assert "recent_steps" not in prompt and "user_message" not in frozen
            pos=frozen["assignment"]["step"]
            i=int(frozen["goals"][0].split()[-1])
            assert ids==[f"unit_{i}",f"unit_{21+pos}"]
            calls.append(i)
            if len(calls)<=workers: gate.wait()
            if interrupt and i==4 and not failed:
                failed=True
                raise RuntimeError("rejected original part")
            result=Stages(markdown=[originals[i-1]+" We add one, so $"+f"{i}+1={i+1}$."])
        elif schema is Explanation:
            pos=prompt["next_step"]
            assert len(ids)==len(groups[pos-1])+1
            focus=prompt["authorized_board_excerpts"]["passages"]
            assert len(focus)==1 and originals[groups[pos-1][0]-1] in focus[0]["text"]
            assert "recent_steps" not in prompt
            if pos==1 and not prompt.get("observations"):
                result=Explanation(calculations=[dict(expression="1+1")])
            else:
                if pos==1: assert prompt["observations"][0]["result"]["result"]=="2"
                notes.append(pos)
                result=Explanation(prompt=f"Worked example {pos}",answer=f"The point of example {pos} is to compare adjacent values.")
        elif schema is LectureBatch:
            assert prompt["next_step"]==5 and len(ids)==26
            result=LectureBatch(steps=[dict(prompt="Review",kind="summary",answer="Check each sum by subtracting one.")])
        else:
            assert (schema is Outline or schema.__name__ == "TeachingAction") and len(ids)==26
            if schema is Outline:
                name,params=_plan(5,size=1)
                params["units"]=[dict(step=j,independent=True,evidence=[*numbers,21+j],
                    parts=[dict(goal=f"Present original {i}",evidence=[i,21+j],focus=i==numbers[0])
                           for i in numbers]) for j,numbers in enumerate(groups,1)]
            else:
                assert "Correct result 22" in json.dumps(prompt["scope"])
                name,params=_accept()
            result=schema.model_validate(params if schema is Outline else {"call":{"tool":name,"arguments":params}})
        return SimpleNamespace(output_parsed=result,activity=[])
    monkeypatch.setattr(Script,"parse_structured",model)
    monkeypatch.setattr(Script,"native_teaching",True,raising=False)
    monkeypatch.setattr(Script,"typed_tools",True,raising=False)
    def run():
        return _run(pair,monkeypatch,[],"用 openclass-course 生成一整节课，新增四个主讲节点和最后一轮方法总结。同步写板书。",
                    "add","independent-examples","同步写板书")
    if interrupt:
        with pytest.raises(RuntimeError,match="rejected original part"):
            run()
        assert len(_path(pair))==1
        progress=status("owner",blank.id,draft_step=1)
        assert progress["board_steps"]==20 and progress["board_total"]==21
        assert progress["status"]=="paused" and "Question 4:" not in progress["drafts"][0]["board"]
        assert "Question 1:" in progress["drafts"][0]["board"]
        assert "Present original" not in json.dumps(progress)
    result,_,_=run()
    assert result.lesson_arranged and sorted(notes)==[1,2,3,4]
    assert sorted(calls)==sorted(list(range(1,22))+([4] if interrupt else []))
    archive=store.load_archive("owner",package_id=package.id)
    validate_ridoc_v3(archive)
    text=branch_replay(archive,blank.id)["document"].content_text
    assert all(text.count(item)==1 for item in originals[:21])
    assert [text.index(item) for item in originals[:21]]==sorted(text.index(item) for item in originals[:21])
    assert [node.kind for node in _path(pair)][-9:]==list("MCMCMCMCM")
    assert not lesson_pool._active


def test_first_available_preview_is_not_an_unfinished_earlier_step():
    from openclass_core.services.teaching_agent.lesson_jobs import _progress
    cache=dict(counts=[2,2,3,3],lectures={},parts={"2/2":{"text":"Third section ready", "figure":"private"}})
    row=dict(id="independent",revision="rev",body=json.dumps(dict(total=5,section_drafts=cache)))
    first=_progress(row,"running")
    assert first["available_steps"]==[3] and first["done"]==0
    assert first["board_steps"]==1 and first["board_total"]==10
    assert first["drafts"]==[dict(number=3,prompt="",answer="",board="Third section ready")]
    assert not _progress(row,"running",1)["drafts"]


def test_missing_shared_page_is_restored_to_each_worker():
    job=_job()
    first=job.data["plan"]["units"][0]
    first["evidence"]=[1,2,3]
    first["parts"].append(dict(goal="Third item",focus=False,figure=False,evidence=[3]))
    bind_units(job)
    assert [p["evidence"] for p in assignments(job)[0]]==[[1,2],[2,3]]
    assert first["parts"][0]["evidence"]==[1]


def test_account_and_service_limits_and_cancelled_work_releases_slots(monkeypatch):
    monkeypatch.setenv("OPENCLASS_LESSON_CONCURRENCY","14")
    monkeypatch.setenv("OPENCLASS_LESSON_WORKERS_PER_ACCOUNT","3")
    monkeypatch.setenv("OPENCLASS_LESSON_WORKERS","2")
    assert lesson_pool.limits()==(2,2,2)
    stopping=threading.Event()
    job=_job()
    pending=iter(range(6))
    peer=threading.Event()
    def work(k):
        if k==0:
            assert peer.wait(4)
        else:
            peer.set()
            assert stopping.wait(4)
    def refuse(k,v):
        raise RuntimeError("version changed")
    with pytest.raises(RuntimeError,match="version changed"):
        lesson_pool.run(job,lambda:next(pending,None),work,refuse,stopping)
    assert stopping.is_set() and not lesson_pool._active


@pytest.mark.parametrize("choice",[None,1,2,4,8])
def test_request_worker_limit_never_overrides_other_budgets(monkeypatch,choice):
    from openclass_core.models import ChatRequest
    request=ChatRequest(message="Teach",lesson_concurrency=choice)
    assert not request.allow_multi_node_edit
    job=_job()
    job.turn.request=request
    monkeypatch.setenv("OPENCLASS_LESSON_WORKERS_PER_ACCOUNT","3")
    monkeypatch.setenv("OPENCLASS_LESSON_CONCURRENCY","8")
    assert lesson_pool.capacity(job)==min(choice or 8,3)
    monkeypatch.setenv("OPENCLASS_LESSON_CONCURRENCY","1")
    assert lesson_pool.capacity(job)==1


@pytest.mark.parametrize("choice",[0,9,False,True,3.5,"4",-1])
def test_strict_worker_choice(choice):
    from openclass_core.models import ChatRequest
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ChatRequest(message="Teach",lesson_concurrency=choice)
