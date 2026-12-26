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


def test_result_only_history_even_for_an_old_client(classroom):
    send, calls = classroom
    legacy = dict(allow_multi_node_edit=True, lesson_concurrency=8)
    question = "先聊，先不改板书。一次加两个节点有什么用？"
    answer = "可以在同一条回复里解释两个问题。"
    _, doc, path = send(question, chat(answer), **legacy)
    assert [n.kind for n in path] == ["C", "M"] and "price 10" in doc.content_text
    assert (path[-1].user_message, path[-1].assistant_message) == (question, answer)
    assert "Use_write" not in str(calls[0][2].model_json_schema())
    msg = "新增两个问答节点，板书上写两道例题。"
    reply, doc, updated = send(msg, write(msg, "## 例题一\n\n第一题\n\n## 例题二\n\n第二题"), **legacy)
    assert "第一题" in doc.content_text and "第二题" in doc.content_text
    assert [n.kind for n in updated] == ["C", "M", "M", "C"]
    assert (updated[1].user_message, updated[1].assistant_message) == (question, answer)
    assert (updated[-2].user_message, updated[-2].assistant_message) == (msg, reply.chatbot_message)
    assert updated[-2].transaction_id == updated[-1].transaction_id
    for _, _, schema in calls:
        assert "Use_nodes" not in str(schema.model_json_schema())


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
    _, doc, path = send("帮我拟份合同", chat(question, True))
    assert is_document_empty(doc) and [node.kind for node in path] == ["C","M"]
    message = "摄影服务，按天结算，双方姓名留空"
    _, doc, path = send(message,write(message, "# 摄影服务协议\n\n双方按天结算。"))
    assert "摄影服务协议" in doc.content_text and question not in doc.content_text
    assert [node.kind for node in path] == ["C","M","M","C"] and len(calls)==2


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
    monkeypatch.setattr(native_sources, "auto_source_retrieval_enabled", lambda owner, database_path=None: False)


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


@pytest.mark.parametrize("message", ["先聊，先不改板书。", "这一轮板书维持原样，我们聊聊。", "只聊一下，不用做任何改动。"])
def test_discussion_without_mutations(message):
    from openclass_core.services.teaching_agent.classroom_board import read_only
    assert read_only(message)


def test_protected_first_paragraph_and_append(classroom):
    send, calls = classroom
    msg = "不要改板书的第一段，只在最后加一句总结。"
    _, doc, nodes = send(msg, ("write", dict(markdown="总结。", reply="已追加。")))
    assert "price 10" in doc.content_text and doc.content_text.endswith("总结。")
    assert [n.kind for n in nodes] == ["C", "M", "C"]


def test_insert_after_heading_then_edit_styled_text(classroom):
    send, calls = classroom
    send("在板书上加入条款", ("write", dict(markdown="## 付款期限\n\n尾段",reply="已写。")))
    _, doc, nodes = send("在付款期限后插入一段", ("write", dict(anchor="付款期限",markdown="期限七天。",reply="已插入。")))
    assert doc.content_text.index("付款期限") < doc.content_text.index("期限七天") < doc.content_text.index("尾段")
    _, doc, nodes = send("请突出七天", ("format_text",dict(before="七天", mark="bold", reply="已突出。")))
    _, doc, nodes = send("把七天改成五天", ("edit", dict(before="七天",after="五天", reply="已改。")))
    assert any(t.get("text") == "五天" and any(mark["type"]=="bold" for mark in t.get("marks",[]))
               for n in doc.content_json["content"] for t in n.get("content", []))
    assert len(calls)==4 and [n.kind for n in nodes] == ["C"]+["M","C"]*4


def test_direct_cell_edit_keeps_table_and_unrelated_formula(classroom):
    send, _ = classroom
    send("加入表格", ("write", dict(markdown="|期限|数量|\n|---|---|\n|七天|15|\n\n$x=2$",reply="已加。")))
    _, doc, path = send("把七天改成五天", ("edit", dict(before="七天",after="五天",reply="已改。")))
    assert any(n["type"] == "table" for n in doc.content_json["content"])
    assert "五天" in doc.content_text and "七天" not in doc.content_text and "x=2" in doc.content_text
    assert [n.kind for n in path] == ["C","M","C","M","C"]


def test_paused_text_reads_only_authorized_legacy_contents(pair, monkeypatch):
    import sqlite3
    import time
    from pathlib import Path
    from openclass_core.services import lesson_access
    from openclass_core.services.teaching_agent.checkpoints import digest, paused_text
    store, course = pair
    lid = course.lessons[0].id
    monkeypatch.setattr(lesson_access, "authorize_lesson", lambda owner, lesson: course.id)
    key = digest([type(store).__name__, "owner", "owner", "", course.id, lid])
    file = Path(store.database_path).with_suffix(".teaching-drafts.sqlite3")
    with sqlite3.connect(file) as db:
        db.execute("CREATE TABLE lesson_arrangement (scope, status, expires, body)")
        body = dict(steps=[dict(prompt="Q",answer="A",private="secret")],boards={"0":"text"})
        db.execute("INSERT INTO lesson_arrangement VALUES(?,?,?,?)", (key,"paused",time.time()+60,json.dumps(body)))
    db.close()
    original = file.read_bytes()
    assert paused_text("owner",lid) == {"drafts":[dict(number=1,prompt="Q",answer="A",board="text")]}
    assert paused_text("other", lid) is None
    assert file.read_bytes()==original
