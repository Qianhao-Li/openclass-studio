"""Concurrency, scoped admission and ordered board assembly."""
import json
import threading
from types import SimpleNamespace
from contextvars import ContextVar
import pytest
from openclass_core.services.teaching_agent import lesson_pool
from openclass_core.services.teaching_agent.lesson_sections import join_boards


def _job():
    return SimpleNamespace(turn=SimpleNamespace(context=SimpleNamespace(owner_user_id="one")),
                           check=lambda:None)


def test_ordered_sources_and_citations():
    doc=join_boards(["Alpha[^1].\n\n[^1]: source A", "Beta[^1].\n\n[^1]: source B"])
    assert doc=="Alpha[^1].\n\nBeta[^2].\n\n[^1]: source A\n[^2]: source B"
    assert join_boards(["A $x_1$.", "B $x_2$."])=="A $x_1$.\n\nB $x_2$."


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

def test_first_available_preview_is_not_an_unfinished_earlier_step():
    from openclass_core.services.teaching_agent.lesson_jobs import _progress
    cache=dict(counts=[2,2,3,3],lectures={},parts={"2/2":{"text":"Third section ready", "figure":"private"}})
    row=dict(id="independent",revision="rev",body=json.dumps(dict(total=5,section_drafts=cache)))
    first=_progress(row,"running")
    assert first["available_steps"]==[3] and first["done"]==0
    assert first["board_steps"]==1 and first["board_total"]==10
    assert first["drafts"]==[dict(number=3,prompt="",answer="",board="Third section ready")]
    assert not _progress(row,"running",1)["drafts"]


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
