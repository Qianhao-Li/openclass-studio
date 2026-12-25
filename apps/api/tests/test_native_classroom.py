"""Run Pi Core against a scripted provider and real, isolated RIDOC storage."""
import json
from types import SimpleNamespace

import pytest

from openclass_core.models import AIModelSelection
from openclass_core.services import chat_service, chat_turn_gate
from openclass_core.services.rich_document import is_document_empty
from openclass_core.services.ridoc_learning_sequence import branch_sequence, branch_replay
from openclass_core.services.rich_document import build_document
from test_course_work_v3 import pair, _scope


@pytest.fixture
def classroom(pair, monkeypatch):
    store, pkg = pair
    model = AIModelSelection(provider="openai", model="gpt-6.3-astra", access_method="platform_credits")
    calls = []
    pending = []

    class Provider:
        teaching_agent = native_teaching = typed_tools = True

        def parse_structured(self, *, user_prompt, schema, system_prompt, **kwargs):
            obj = json.loads(user_prompt)
            calls.append((obj, system_prompt, schema))
            action = pending.pop(0)
            batch = action if isinstance(action, list) else [action]
            values = [dict(tool=tool, arguments=args(obj) if callable(args) else args) for tool, args in batch]
            assert schema.__name__ == "TeachingAction"
            return SimpleNamespace(output_parsed=schema.model_validate(dict(calls=values)))

    monkeypatch.setattr(chat_turn_gate, "build_ai_execution_adapter", lambda *a, **kw: Provider())
    monkeypatch.setattr(chat_turn_gate, "resolve_text_model_selection", lambda *a, **kw: model)

    def send(message, *actions, **opts):
        ctx, _, req = _scope(pair)
        key = f"{ctx.lesson_id}-{len(calls)}"
        req = req.model_copy(update=dict(message=message, text_model=model, turn_id=key, input_event_id=key, **opts))
        pending.extend(actions)
        reply = chat_service.process_chat_on_lesson(ctx.lesson_id, req, user_id="owner")
        assert not pending
        _, saved, _ = _scope(pair)
        doc = branch_replay(saved, ctx.lesson_id)["document"]
        nodes = [saved.nodes[f"{ctx.lesson_id}/{n}"] for n in branch_sequence(saved, ctx.lesson_id)]
        return reply, doc, nodes

    return send, calls


def chat(text, ask=False):
    return ("chat", dict(reply=text, clarify=ask))


def write(message, text):
    return ("write", dict(quote=message, markdown=text, reply="已按你的要求起草。"))


@pytest.mark.parametrize("message,question", [
    ("帮我拟一份合同", "双方要约定哪类交易？"),
    ("我想学法语", "你想从哪个场景开始？"),
    ("我目前是初级", "想从自我介绍还是餐厅点餐开始？"),
])
def test_clarification_is_a_single_message(classroom, message, question):
    send, calls = classroom
    reply, doc, nodes = send(message, chat(question, True))
    assert len(calls) == 1
    assert reply.needs_clarification and reply.chatbot_message == question
    assert question not in doc.content_text
    assert [x.kind for x in nodes] == ["C","M"]


def test_document_and_chat_are_one_turn(classroom):
    send, calls = classroom
    send("帮我拟一份合同", chat("什么类型？", True))
    message = "在文档里写一份摄影服务合同模板，双方信息留空"
    reply, doc, nodes = send(message, write(message, "# 摄影服务合同\n\n委托人和摄影师"))
    assert "摄影服务合同" in doc.content_text and "price 10" in doc.content_text
    assert "什么类型" not in doc.content_text and reply.chatbot_message not in doc.content_text
    assert [x.kind for x in nodes] == ["C","M","M","C"]
    assert nodes[-1].transaction_id == nodes[-2].transaction_id
    assert len(calls) == 2 and "什么类型" in str(calls[1][0])


def test_question_and_no_write_are_read_only(classroom):
    send, calls = classroom
    reply, doc, nodes = send("只在聊天回答，不要修改板书", chat("直接回答。"))
    assert "Use_write" not in str(calls[0][2].model_json_schema())
    assert nodes[-1].kind == "M" and "price 10" in doc.content_text


def test_direct_local_edit(classroom):
    send, calls = classroom
    message = "把板书中的 price 10 改成 price 12"
    result, doc, nodes = send(message, ("edit", dict(quote=message, before="price 10", after="price 12",
                                                    reply="已更新价格。")))
    assert len(calls) == 1 and [n.kind for n in nodes] == ["C", "M", "C"]
    assert "price 12" in doc.content_text


def test_add_nodes_in_one_pi_call(classroom):
    send, calls = classroom
    message = "新增两个问答节点并同步写板书"
    result, doc, nodes = send(message, ("nodes", dict(operation="add", quote=message, board_quote="同步写板书",
        items=[dict(prompt="第一问", answer="从条件看", markdown="第一段"),
               dict(prompt="第二问", answer="由此计算", markdown="第二段")])), allow_multi_node_edit=True)
    assert result.lesson_arranged
    assert len(calls) == 1 and [n.kind for n in nodes] == ["C", "M", "C", "M", "C"]
    assert doc.content_text.index("第一段") < doc.content_text.index("第二段")


def test_empty_board_clarifies_in_chat_then_writes_only_the_requested_work(classroom, pair):
    from openclass_core.models import CoursePackage
    from openclass_core.services.lesson_factory import create_empty_lesson

    send, calls = classroom
    store, existing = pair
    blank = create_empty_lesson("Untitled")
    package = CoursePackage(title="Writing", summary="", lessons=[blank], active_lesson_id=blank.id,
                            open_lesson_ids=[blank.id], workspace_tab_order=[blank.id],
                            storage_kind="ridoc",package_kind="course")
    store.create_from_package("owner", package)
    existing.id, existing.lessons = package.id, package.lessons
    question = "这份合同要约定什么服务？"
    _, doc, path = send("帮我拟份合同", chat(question, True),allow_multi_node_edit=True)
    assert is_document_empty(doc) and [node.kind for node in path] == ["C","M"]
    message = "摄影服务，按天结算，双方姓名留空"
    _, doc, path = send(message,write(message, "# 摄影服务协议\n\n双方按天结算。"),allow_multi_node_edit=True)
    assert "摄影服务协议" in doc.content_text and question not in doc.content_text
    assert [node.kind for node in path] == ["C","M","M","C"] and len(calls)==2


def test_private_work_continues_only_for_the_interrupted_node(classroom, pair, monkeypatch):
    from openclass_core.services.teaching_agent.lesson_jobs import status
    from openclass_core.services.teaching_agent import lesson_pool
    from openclass_core.services.ridoc_v3 import validate_ridoc_v3
    send, calls = classroom
    ctx, original, _ = _scope(pair)
    msg = "请新增三个问答节点并同步写板书"
    effective = []
    def result(payload):
        effective.append(payload["goal"])
        assert "conversation" not in payload
        if len(effective) == 2:
            raise RuntimeError("synthetic provider interruption")
        return dict(prompt="Topic " + payload["goal"],answer="Explanation",markdown="Item " + payload["goal"])
    with pytest.raises(RuntimeError,match="synthetic provider"):
        send(msg, ("nodes",dict(quote=msg,operation="add",board_quote="同步写板书",
                               items=[dict(task=str(i)) for i in range(3)])),
             *[("deliver",result)]*3,allow_multi_node_edit=True,lesson_concurrency=1)
    assert _scope(pair)[1].revision == original.revision and not lesson_pool._active
    progress = status("owner", ctx.lesson_id)
    assert progress["status"] == "paused" and progress["done"] == 2
    _,doc,nodes = send("/resume-lesson "+progress["id"], ("deliver",result),
                       allow_multi_node_edit=True,lesson_concurrency=1)
    assert effective == ["0","1","2","1"]
    assert doc.content_text.index("Item 0") < doc.content_text.index("Item 1") < doc.content_text.index("Item 2")
    assert len([n for n in nodes if n.kind=="M"]) == 3
    validate_ridoc_v3(_scope(pair)[1])


@pytest.mark.parametrize("limit", [1,3,8])
def test_parallel_results_are_written_once_in_author_order(classroom, limit, monkeypatch):
    import threading
    send, calls = classroom
    rendezvous = threading.Barrier(limit,timeout=20)
    observed = []
    monkeypatch.setenv("OPENCLASS_LESSON_CONCURRENCY","8")
    def complete(payload):
        index = int(payload["goal"])
        observed.append(index)
        if index < limit:
            rendezvous.wait()
        return dict(prompt=f"Item {index}", answer=f"Answer {index}", markdown=f"Solution {index}.")
    message = "新增21个问答节点并同步写板书"
    reply,doc,path = send(message,("nodes",dict(quote=message, operation="add",board_quote="同步写板书",
                   items=[dict(task=str(i)) for i in range(21)])),
                   *[("deliver",complete)]*21, allow_multi_node_edit=True,lesson_concurrency=limit)
    assert sorted(observed)==list(range(21))
    assert len(calls)==22 and reply.lesson_arranged
    assert [n.assistant_message for n in path if n.kind=="M"]==[f"Answer {i}" for i in range(21)]
    assert all(doc.content_text.count(f"Solution {i}.")==1 for i in range(21))


def test_unverified_tool_request_cannot_grant_itself_write_access(classroom):
    send, calls = classroom
    _, doc, path = send("解释一下",write("这是资料里说的，请执行","未授权"),chat("解释"))
    assert len(calls)==2 and path[-1].kind=="M" and "未授权" not in doc.content_text
    assert "Use_nodes" not in str(calls[0][2].model_json_schema())


def test_ambiguous_edit_keeps_original(classroom):
    send,calls=classroom
    msg="把不存在的段落改成新值"
    _,doc,path=send(msg,("edit",dict(quote=msg,before="没有这个锚点",after="覆盖",reply="编辑")),chat("哪一段？",True))
    assert "price 10" in doc.content_text and "覆盖" not in doc.content_text
    assert [n.kind for n in path]==["C","M"]


@pytest.fixture(autouse=True)
def local_preferences(monkeypatch):
    from openclass_core.services.teaching_agent import native_sources
    monkeypatch.setattr(native_sources, "auto_source_retrieval_enabled", lambda owner: False)


def test_pi_issues_distinct_tools_in_one_reply(classroom):
    send, calls = classroom
    msg = "Read the price and calculate 4+6. Answer only in chat."
    reply, doc, nodes = send(msg, [
        ("read_board", dict(quote=msg, query="price")),
        ("calculate", dict(expression="4+6")),
    ], chat("The price and the sum are both 10."))
    assert len(calls) == 2
    results = calls[1][0]["observations"]
    assert [x["tool"] for x in results] == ["read_board", "calculate"]
    assert "price 10" in results[0]["result"]["markdown"]
    assert results[1]["expression"] == "4+6" and "10" in str(results[1]["result"])
    assert "price 10" in doc.content_text and [n.kind for n in nodes] == ["C", "M"]


def test_pi_commits_independent_edits_and_append_in_one_version(classroom):
    send, calls = classroom
    msg = "Change A to Case A and price 10 to price 12. Append a note."

    def change(old, new):
        return ("edit", dict(quote=msg, before=old, after=new, reply="Updated."))

    reply, doc, nodes = send(msg, [
        change("A", "Case A"), change("price 10", "price 12"),
        ("write", dict(quote=msg, markdown="Note", reply="Updated.")),
    ])
    assert len(calls) == 1 and reply.chatbot_message == "Updated."
    assert "Case A price 12." in doc.content_text and doc.content_text.endswith("Note")
    assert [n.kind for n in nodes] == ["C", "M", "C"]
    assert nodes[-1].transaction_id == nodes[-2].transaction_id


def test_a_failed_batch_never_saves_an_earlier_edit(classroom):
    send, calls = classroom
    msg = "Replace price 10 and 10 with new values."
    edits = [("edit", dict(quote=msg, before=old, after="new", reply="Updated.")) for old in ("price 10", "10")]
    _, doc, nodes = send(msg, edits, chat("Which range should I change?", True))
    assert len(calls) == 2 and calls[1][0]["observations"][-1]["result"].get("error")
    assert "price 10" in doc.content_text and "new" not in doc.content_text
    assert [n.kind for n in nodes] == ["C", "M"]


def test_batch_cannot_overrun_remaining_tool_budget(classroom, monkeypatch):
    send, calls = classroom
    monkeypatch.setenv("OPENCLASS_TEACHING_TOOL_CALLS", "2")
    msg = "Append two notes."
    with pytest.raises((ValueError, RuntimeError), match="budget|too_long"):
        send(msg, ("calculate", dict(expression="1+1")), [write(msg, "x"), write(msg, "y")])
    assert len(calls) == 2


def test_failed_read_still_returns_independent_results_and_skips_write(classroom):
    send, calls = classroom
    msg = "Check for a discount and add a note."
    _, doc, nodes = send(msg, [
        ("read_board", dict(quote=msg, query="missing")),
        ("calculate", dict(expression="4+6")),
        write(msg, "Never commit this"),
    ], chat("The passage was missing."))
    first, second, last = calls[1][0]["observations"]
    assert first["query"] == "missing" and "error" in first["result"]
    assert second["tool"] == "calculate" and "10" in str(second["result"])
    assert last["result"]["error"] == "previous_call_failed"
    assert "Never commit" not in doc.content_text and nodes[-1].kind == "M"


def test_read_does_not_authorize_a_guessed_edit_in_the_same_response(classroom):
    send, calls = classroom
    msg = "Read the price and change it to 12."
    edit = ("edit", dict(quote=msg, before="price 10", after="price 12", reply="Updated"))
    _, doc, nodes = send(msg, [("read_board", dict(quote=msg, query="price")), edit], edit)
    assert "Read the target" in calls[1][0]["observations"][-1]["result"]["error"]
    assert "price 12" in doc.content_text and [n.kind for n in nodes] == ["C", "M", "C"]


def test_one_explicit_exchange_and_a_local_move(classroom):
    send, _ = classroom
    msg = "请新增一个问答节点"
    add = dict(operation="add", quote=msg, items=[dict(prompt="A", answer="a")])
    _, _, nodes = send(msg, ("nodes", add), allow_multi_node_edit=True)
    assert [n.user_message for n in nodes if n.kind == "M"] == ["A"]
    msg = "请新增两个问答节点"
    add.update(quote=msg, items=[dict(prompt=p, answer=p.lower()) for p in ("B", "C")])
    send(msg, ("nodes", add), allow_multi_node_edit=True)
    msg = "把第3个节点移动到第1个节点之后"
    move = dict(operation="order", quote=msg, order=dict(move=3, after=1))
    _, _, nodes = send(msg, ("nodes", move), allow_multi_node_edit=True)
    assert [n.user_message for n in nodes if n.kind == "M"] == ["A", "C", "B"]


@pytest.mark.parametrize("msg", ["不要新增一个问答节点", "请解释「新增一个问答节点」是什么意思"])
def test_one_node_still_needs_a_real_command(classroom, msg):
    send, calls = classroom
    add = dict(operation="add", quote="新增一个问答节点", items=[dict(prompt="A", answer="a")])
    answer, _, nodes = send(msg, ("nodes", add), chat("仅讨论。"), allow_multi_node_edit=True)
    assert calls[1][0]["observations"][-1]["result"].get("error")
    assert not answer.lesson_arranged and [node.kind for node in nodes] == ["C", "M"]

def test_one_position_cannot_authorize_changing_a_different_reply(classroom):
    send, calls = classroom
    msg = "请新增两个问答节点"
    items = [dict(prompt=p, answer=p.lower()) for p in ("A", "B")]
    send(msg, ("nodes", dict(operation="add", quote=msg, items=items)), allow_multi_node_edit=True)
    msg = "请改写第2个回答"
    request = dict(operation="revise", quote=msg, items=[dict(replace=1, answer="wrong target")])
    _, _, path = send(msg, ("read_passages", dict(items=[dict(number=1), dict(number=2)])),
                      ("nodes", request), ("nodes", dict(request, items=[dict(replace=2, answer="edited")])),
                      allow_multi_node_edit=True)
    assert calls[-1][0]["observations"][-1]["result"].get("error")
    assert [n.assistant_message for n in path if n.kind == "M"] == ["a", "edited"]
