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
            # A scripted final turn sees the real tool result, just like a provider.
            if not pending:
                assert obj["observations"][-1]["result"].get("applied")
                pending.append(chat("已修改。"))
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


def replace_args(*, before, after, **rest):
    return dict(operations=[dict(before=before, after=after)], **rest)


def chat(text, ask=False):
    return ("chat", dict(reply=text, clarify=ask))


def write(message, text):
    return ("write", dict(quote=message, markdown=text))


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
    assert len(calls) == 3 and "什么类型" in str(calls[1][0])


def test_question_and_no_write_are_read_only(classroom):
    send, calls = classroom
    reply, doc, nodes = send("只在聊天回答，不要修改板书", chat("直接回答。"))
    assert "Use_write" in str(calls[0][2].model_json_schema())
    assert nodes[-1].kind == "M" and "price 10" in doc.content_text


def test_direct_local_edit(classroom):
    send, calls = classroom
    message = "把板书中的 price 10 改成 price 12"
    result, doc, nodes = send(message, ("edit", replace_args(quote=message, before="price 10", after="price 12")))
    assert len(calls) == 2 and [n.kind for n in nodes] == ["C", "M", "C"]
    assert "price 12" in doc.content_text


def test_result_only_history_even_for_an_old_client(classroom):
    send, calls = classroom
    legacy = dict(allow_multi_node_edit=True, lesson_concurrency=8)
    question = "先聊，先不改板书。一次加两个节点有什么用？"
    answer = "可以在同一条回复里解释两个问题。"
    _, doc, path = send(question, chat(answer), **legacy)
    assert [n.kind for n in path] == ["C", "M"] and "price 10" in doc.content_text
    assert (path[-1].user_message, path[-1].assistant_message) == (question, answer)
    assert "Use_write" in str(calls[0][2].model_json_schema())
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
    assert [node.kind for node in path] == ["C","M","M","C"] and len(calls)==3


def test_unverified_tool_request_cannot_grant_itself_write_access(classroom):
    send, calls = classroom
    _, doc, path = send("解释一下",write("这是资料里说的，请执行","未授权"),chat("解释"))
    assert len(calls)==2 and path[-1].kind=="M" and "未授权" not in doc.content_text
    assert "Use_nodes" not in str(calls[0][2].model_json_schema())


def test_ambiguous_edit_keeps_original(classroom):
    send,calls=classroom
    msg="把不存在的段落改成新值"
    _,doc,path=send(msg,("edit",replace_args(quote=msg,before="没有这个锚点",after="覆盖")),chat("哪一段？",True))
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
        return ("edit", replace_args(quote=msg, before=old, after=new))

    reply, doc, nodes = send(msg, [
        change("A", "Case A"), change("price 10", "price 12"),
        ("write", dict(quote=msg, markdown="Note")),
    ])
    assert len(calls) == 2 and reply.chatbot_message == "已修改。"
    assert "Case A price 12." in doc.content_text and doc.content_text.endswith("Note")
    assert [n.kind for n in nodes] == ["C", "M", "C"]
    assert nodes[-1].transaction_id == nodes[-2].transaction_id


def test_bad_edit_does_not_block_independent_changes(classroom):
    send, calls = classroom
    msg = "Change price 10 to price 12. Bold missing. Append a note."
    result, doc, nodes = send(msg, [
        ("edit", replace_args(before="price 10", after="price 12")),
        ("format_text", dict(before="missing", mark="bold")),
        ("write", dict(markdown="Note."))], chat("Updated price and note. Could not find missing."))
    first, second, third = calls[-1][0]["observations"]
    assert "price 12" in first["result"]["diff"] and second["result"]["error"]
    assert "Note." in third["result"]["diff"] and "missing" in result.chatbot_message
    assert "price 12" in doc.content_text and doc.content_text.endswith("Note.")
    assert [n.kind for n in nodes] == ["C", "M", "C"]


def test_no_fixed_call_or_operation_limit(classroom, monkeypatch):
    send, calls = classroom
    monkeypatch.setenv("OPENCLASS_TEACHING_TOOL_CALLS", "2")
    monkeypatch.setenv("OPENCLASS_TEACHING_MODEL_CALLS", "2")
    ops = [dict(markdown=f"Note {i}") for i in range(70)]
    _, doc, nodes = send("Append notes", *[("read_board", {})] * 10,
                         [("calculate", dict(expression="4+6"))] * 28,
                         ("edit", dict(operations=ops)), chat("Added notes."))
    assert len(calls) == 13 and "Note 69" in doc.content_text
    assert [n.kind for n in nodes] == ["C", "M", "C"]


def test_cannot_finish_in_the_same_step_as_an_edit(classroom):
    send, calls = classroom
    result, doc, nodes = send("Add a note", [("write", dict(markdown="Note.")), chat("Premature")], chat("After editing"))
    assert "results" in calls[-1][0]["observations"][-1]["result"]["error"]
    assert result.chatbot_message == "After editing" and doc.content_text.endswith("Note.")
    assert [n.kind for n in nodes] == ["C", "M", "C"]


def test_edit_then_read_then_continue_before_reply(classroom):
    send, calls = classroom
    msg = "Replace price 10 with five, style five and add a note"
    def next_action(payload):
        assert "five" in payload["observations"][-1]["result"]["markdown"]
        return dict(before="five", mark="bold")
    result, doc, nodes = send(msg, ("edit", replace_args(before="price 10", after="five")),
        ("read_board", {}), ("format_text", next_action), ("write", dict(markdown="Note.")), chat("All done."))
    assert len(calls) == 5 and "reply" not in calls[0][2].model_json_schema()["$defs"]["Edit"]["properties"]
    assert result.chatbot_message == "All done." and "**five**" in doc.content_text
    assert "Note." in doc.content_text and [n.kind for n in nodes] == ["C", "M", "C"]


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
    edit = ("edit", replace_args(quote=msg, before="price 10", after="price 12"))
    _, doc, nodes = send(msg, [("read_board", dict(quote=msg, query="price")), edit], edit)
    assert "Read the target" in calls[1][0]["observations"][-1]["result"]["error"]
    assert "price 12" in doc.content_text and [n.kind for n in nodes] == ["C", "M", "C"]


@pytest.mark.parametrize("message", ["先聊，先不改板书。", "这次别往板书上写", "Do not write. Explain the paragraph."])
def test_discussion_keeps_tools_available_without_writing(classroom, message):
    send, calls = classroom
    _, doc, path = send(message, chat("这里讲的是价格。"))
    assert "Use_edit" in str(calls[0][2].model_json_schema())
    assert "price 10" in doc.content_text and [n.kind for n in path] == ["C", "M"]


def test_protected_first_paragraph_and_append(classroom):
    send, calls = classroom
    msg = "不要改板书的第一段，只在最后加一句总结。"
    _, doc, nodes = send(msg, ("write", dict(markdown="总结。")))
    assert "price 10" in doc.content_text and doc.content_text.endswith("总结。")
    assert [n.kind for n in nodes] == ["C", "M", "C"]


def test_insert_after_heading_then_edit_styled_text(classroom):
    send, calls = classroom
    send("在板书上加入条款", ("write", dict(markdown="## 付款期限\n\n尾段")))
    _, doc, nodes = send("在付款期限后插入一段", ("write", dict(anchor="付款期限",markdown="期限七天。")))
    assert doc.content_text.index("付款期限") < doc.content_text.index("期限七天") < doc.content_text.index("尾段")
    _, doc, nodes = send("请突出七天", ("format_text",dict(before="七天", mark="bold")))
    _, doc, nodes = send("把七天改成五天", ("edit", replace_args(before="七天",after="五天")))
    assert any(t.get("text") == "五天" and any(mark["type"]=="bold" for mark in t.get("marks",[]))
               for n in doc.content_json["content"] for t in n.get("content", []))
    assert len(calls)==8 and [n.kind for n in nodes] == ["C"]+["M","C"]*4


def test_direct_cell_edit_keeps_table_and_unrelated_formula(classroom):
    send, _ = classroom
    send("加入表格", ("write", dict(markdown="|期限|数量|\n|---|---|\n|七天|15|\n\n$x=2$")))
    _, doc, path = send("把七天改成五天", ("edit", replace_args(before="七天",after="五天")))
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


def test_insertions_follow_model_order_after_same_heading_and_do_not_retarget(classroom):
    send, calls = classroom
    send("写题目", ("write", dict(markdown="## 例题\n\n原段落")))
    msg = "在例题后依次加入第一步、第二步，再追加小结"
    _, doc, nodes = send(msg, [
        ("write", dict(anchor="例题", markdown="第一步，重读例题。")),
        ("write", dict(anchor="例题", markdown="第二步，计算。")),
        ("write", dict(markdown="小结。")),
    ])
    assert doc.content_text.endswith("## 例题\n\n第一步，重读例题。\n\n第二步，计算。\n\n原段落\n\n小结。")
    assert len(calls) == 4 and [n.kind for n in nodes] == ["C", "M", "C", "M", "C"]


@pytest.mark.parametrize("reverse", [False, True])
def test_independent_edit_and_format_keep_one_saved_change(classroom, reverse):
    send, calls = classroom
    send("写两段", ("write", dict(markdown="周期为**七天**。\n\n每天记录一次。")))
    work = [("edit", replace_args(before="七天", after="五天")),
            ("format_text", dict(before="每天记录一次", mark="bold"))]
    msg = "把七天改成五天，并加粗每天记录一次。"
    reply, doc, path = send(msg, work[::-1] if reverse else work)
    assert reply.chatbot_message == "已修改。"
    assert "周期为**五天**" in doc.content_text and "**每天记录一次**" in doc.content_text
    assert len(calls) == 4 and [n.kind for n in path] == ["C", "M", "C", "M", "C"]
    assert path[-1].transaction_id == path[-2].transaction_id


def test_format_across_styles_preserves_marks_and_does_not_cross_objects(classroom):
    send, _ = classroom
    send("写两段", ("write", dict(markdown="周期为**七天**。\n\n速度 $v$ 变化。")))
    _, doc, _ = send("给周期为七天加下划线", ("format_text", dict(before="周期为七天", mark="underline")))
    runs = doc.content_json["content"][1]["content"]
    assert "".join(t["text"] for t in runs if {"type":"underline"} in t.get("marks",[])) == "周期为七天"
    assert any({"type":"bold"} in t.get("marks",[]) and t["text"]=="七天" for t in runs)
    _, same, path = send("给速度  变化加粗", ("format_text",dict(before="速度  变化",mark="bold")),
                         chat("请选中需要修改的文字。"))
    assert same.content_json == doc.content_json and path[-1].kind == "M"


def test_ambiguous_and_overlapping_edits_preserve_original(classroom):
    send, _ = classroom
    _, doc, path = send("把price 10改成price 12，同时加粗10",
        ("edit", dict(operations=[dict(before="price 10",after="price 12"),dict(before="10",mark="bold")])),
        chat("请说明加粗的范围。"))
    assert "price 10" in doc.content_text and [n.kind for n in path] == ["C","M"]


def test_prior_request_does_not_lock_later_edits_and_tools_see_results(classroom, pair):
    send, calls = classroom
    text = "上次我说，先不改板书。现在把 price 10 改为五天，给新文字加粗，再追加报名时间。"
    _, doc, nodes = send(text, [
        ("edit", replace_args(before="price 10", after="五天")),
        ("format_text", dict(before="五天", mark="bold")),
        ("write", dict(markdown="周五报名。")),
    ])
    assert len(calls) == 2 and [n.kind for n in nodes] == ["C", "M", "C"]
    assert "**五天**" in doc.content_text and "周五报名" in doc.content_text
    assert nodes[-1].transaction_id == nodes[-2].transaction_id


def test_original_anchor_survives_rename_and_reuse(classroom):
    send, _ = classroom
    send("添加作业", ("write", dict(markdown="# 作业\n\n原文。\n\n# 课堂")))
    text = "在作业后加讲评，作业改叫练习，课堂改成作业。"
    _, doc, _ = send(text, [
        ("edit", replace_args(before="作业", after="练习")),
        ("edit", replace_args(before="课堂", after="作业")),
        ("write", dict(anchor="作业", markdown="讲评。")),
    ])
    assert "# 练习\n\n讲评。\n\n原文。\n\n# 作业" in doc.content_text


def test_edit_the_newly_inserted_text(classroom):
    send, _ = classroom
    _, doc, _ = send("补一段截止日期，并强调日期。", [
        ("write", dict(markdown="截止时间为周五。")),
        ("format_text", dict(before="周五", mark="bold")),
    ])
    assert "**周五**" in doc.content_text


def test_combined_edits_use_original_offsets_preserve_table_and_case(classroom):
    send, calls = classroom
    send("加入数据表", ("write", dict(markdown="|数据|状态|\n|---|---|\n|期限七天到期|保留|")))
    _, doc, _ = send("将七天改成十五天，给到期加下划线。", [
        ("edit", replace_args(before="七天",after="十五天")),
        ("format_text",dict(before="到期",mark="underline")),
    ])
    assert "期限十五天" in doc.content_text and "保留" in doc.content_text
    assert "到期" in doc.content_html and "underline" in str(doc.content_json)
    single = doc.content_json
    _, original, _ = send("给一次加粗，另外把十五天改成十天", [
        ("edit", replace_args(before="十五天",after="十天")),
        ("format_text",dict(before="一次",mark="bold")),
    ],chat("没有找到“一次”。"))
    assert original.content_json != single and "期限十天" in original.content_text


def test_multi_anchor_and_repeated_insertions_do_not_copy_or_reverse_notes(classroom):
    send, _ = classroom
    send("先写两节", ("write",dict(markdown="# 甲节\n\n# 乙节")))
    a = [("write",dict(anchor=h,markdown=t)) for h,t in
         [("甲节","第一步"),("乙节","第三步"),("甲节","第二步"),("乙节","第四步")]]
    _, doc, _ = send("分别在甲节和乙节下插入两步",a)
    assert doc.content_text.endswith("# 甲节\n\n第一步\n\n第二步\n\n# 乙节\n\n第三步\n\n第四步")


def test_failed_tool_cannot_report_success_and_a_repaired_edit_is_not_failed(classroom):
    send, _ = classroom
    result, doc, nodes = send("替换没有的段落",
        ("edit", replace_args(before="没有的段落", after="不该写入")), chat("没有匹配到。"))
    assert result.board_document_operation_status == "failed"
    assert result.board_document_operation_failure_reason
    assert [n.kind for n in nodes]==["C","M"] and "price 10" in doc.content_text
    result, doc, nodes=send("将price 10改为price 12",
        ("edit",replace_args(before="price 100",after="price 12")),
        ("edit",replace_args(before="price 10",after="price 12")))
    assert result.board_document_operation_status=="succeeded" and "price 12" in doc.content_text


def test_mixed_attachment_keeps_selected_page_grant_and_file_hash(tmp_path,monkeypatch):
    from openclass_core.models import ChatRequest,ChatAttachmentRef,SourceIngestionRecord,SourceQueryScope,SourceQueryRef
    from openclass_core.services import teaching_attachments as ta
    from hashlib import sha256
    raw=b"demo";pdf=tmp_path/"sample.pdf";pdf.write_bytes(raw)
    title="sample.pdf"
    source=SourceIngestionRecord(id="p",package_id="demo",title=title,file_name=title,mime_type="application/pdf",
                                 metadata={"content_hash":sha256(raw).hexdigest()},status="ready")
    monkeypatch.setattr(ta,"verify_chat_attachments",lambda **kw:[SimpleNamespace(source=source,path=pdf)])
    q=ChatRequest(message="请结合指定页和试题解释",attachments=[ChatAttachmentRef(
        source_ingestion_id="p",name=title,mime_type=source.mime_type,status="ready")],source_query_scope=SourceQueryScope(
        mode="page_range",refs=[SourceQueryRef(source_ingestion_id="book",source_content_hash="a"*64,
                                                page_start=3,page_end=4,pdf_context="strict")]))
    for readonly in (True,False):
        scoped,_=ta.prepare_teaching_attachments(q,user_id="owner",package_id="demo",board_write_opt_out=readonly)
        ref,attachment=scoped.source_query_scope.refs
        assert (ref.source_ingestion_id,ref.page_start,ref.page_end,ref.pdf_context)==("book",3,4,"strict")
        assert attachment.source_content_hash==source.metadata["content_hash"]
        assert len(q.source_query_scope.refs)==1

def test_mark_styled_passage_twice_after_reading_it(classroom):
    send, _ = classroom
    send("写复习计划", ("write", dict(markdown="周期为**七天**。")))
    _, doc, _ = send("请把复习周期整句加下划线，并将天数设为斜体。", ("read_board", {}), [
        ("format_text", dict(before="周期为七天", mark="underline")),
        ("format_text", dict(before="七天", mark="italic")),
    ])
    runs = doc.content_json["content"][-1]["content"]
    word = next(leaf for leaf in runs if leaf["text"] == "七天")
    assert {m["type"] for m in word["marks"]} == {"bold", "italic", "underline"}


def test_source_note_keeps_sentence_and_uses_verified_local_page(monkeypatch):
    from openclass_core.models import SourceCitation
    from openclass_core.services.google_sources import turn_evidence
    from openclass_core.services.interface_locale import interface_locale_context
    from openclass_core.services.teaching_agent.classroom_board import Edit, apply

    item = SourceCitation(evidence_id="evidence_page", citation_number=1, source_id="s", source_title="原题.pdf",
                          source_document_id="d", source_content_hash="f"*64, block_ids=["b"], page_start=3, page_end=3)
    monkeypatch.setattr(turn_evidence, "current_citation_binding", lambda: ([item], set()))
    monkeypatch.setattr(turn_evidence, "current_pdf_evidence_ids", lambda: {item.evidence_id})
    work = SimpleNamespace(batch_blocks=None, written=[], document=build_document(title="例题", content_text="此处内容待修改。"),
        source_batch=SimpleNamespace(evidence_items=[SimpleNamespace(id=item.evidence_id)]),
        request=SimpleNamespace(message="将内容改成原文并标出处"))
    with interface_locale_context("zh-CN"):
        assert not apply(work, "edit", Edit(operations=[dict(before="内容", after="原文[^1]")]))
    assert "此处原文[^1]待修改。" in work.document.content_text
    assert "原题.pdf，PDF 第 3 页。" in work.document.content_text


def test_failed_edit_cannot_leave_a_success_message_on_replay(classroom, pair):
    send, _ = classroom
    text = "将不存在的文字改为五天"
    result, _, path = send(text, ("edit", replace_args(before="不存在的文字", after="五天")), chat("已修改。"))
    assert result.board_document_operation_status == "failed"
    assert "已修改。" not in result.chatbot_message
    ctx, archive, req = _scope(pair)
    replay = chat_service._replay_completed_ridoc_turn(ctx.store, archive, req.model_copy(update={
        "message": text, "turn_id": path[-1].transaction_id}), user_id="owner",
        package_id=ctx.package_id, lesson_id=ctx.lesson_id)
    assert replay.board_document_operation_status == "failed"
    assert replay.board_document_operation_failure_reason == result.board_document_operation_failure_reason
    assert replay.chatbot_message == result.chatbot_message


def test_one_edit_records_all_requested_operations_or_none(classroom):
    send, calls = classroom
    send("追加练习周期", write("追加练习周期", "练习周期为七天。"))
    message = "上次我说，先不改板书。现在把七天改成五天，给五天加粗，再追加周五截止报名。"
    steps = [dict(before="七天", after="五天"), dict(before="五天", mark="bold"), dict(markdown="周五截止报名。")]
    result, doc, nodes = send(message, ("edit", dict(operations=steps)))
    assert len(calls) == 4 and result.board_document_operation_status == "succeeded"
    assert doc.content_text.endswith("练习周期为**五天**。\n\n周五截止报名。")
    assert [n.kind for n in nodes] == ["C", "M", "C", "M", "C"]
    failed, same, _ = send("把五天改为两天，另外强调无人报名", ("edit", dict(operations=[
        dict(before="五天", after="两天"), dict(before="无人报名", mark="bold")])), chat("找不到原文。"))
    assert failed.board_document_operation_status == "failed" and same.content_json == doc.content_json
