import pytest

from openclass_core.services.teaching_agent.workspace import Workspace
from openclass_core.services.teaching_agent.tasks import _handoff, review_writing
from openclass_core.services.teaching_agent.runner import run
from test_teaching_workspace import Script
from types import SimpleNamespace as Obj


def test_two_read_offsets_survive_and_unread_gaps_are_absent():
    w = Workspace(goal="Compare", target="X", passages=[("Part", "Definition " + "x" * 3100 + "Conclusion")])
    w.act("read_passage", {"number": 1})
    w.act("read_passage", {"number": 1, "offset": 3000})
    w.act("deliver_candidate", {"version": 0, "passages": [1]})
    evidence = _handoff(w)["passages"]
    assert [item["offset"] for item in evidence] == [0, 3000]
    assert evidence[0]["text"].startswith("Definition") and evidence[-1]["text"].endswith("Conclusion")


def test_partial_review_keeps_corrected_text_and_isolates_second_issue():
    adapter = Script([("apply_patch", {"version": 0, "before": "2 + 2 = 5", "after": "2 + 2 = 4"}),
                      ("deliver_candidate", {"version": 1, "unresolved": "Check the second line",
                                             "unresolved_excerpts": ["3 + 3 = 8"]})])
    req = Obj(source_document_path=None, image_inputs=[], requirement=Obj(learning_goal="Add"), teaching_plan="Add")
    t, text = review_writing(adapter, req, (None, "2 + 2 = 5\n\n3 + 3 = 8"), activity=None, cancelled=None)
    assert text.startswith("2 + 2 = 4") and "3 + 3 = 8" not in text and len(text.split("\n\n")) == 2


def test_declared_reading_is_distinct_from_access_to_write():
    work = Workspace(goal="related", target="", passages=[("A", "alpha"), ("B", "beta")])
    result = work.act("read_passages", {"items": [{"number":1}, {"number":2}]})
    assert [row["text"] for row in result["items"]] == ["alpha", "beta"]
    assert work.act("apply_patches", {})["error"] == "unavailable_tool"
    assert work.act("deliver_candidate", {"version":0, "passages":[1,2]})["candidate_received"]


def test_batch_edit_validation_and_restore():
    work = Workspace(goal="clarify", target="", draft="First fact\n\nLast fact")
    edits = [{"before":"First","after":"Earlier"},{"before":"Invalid","after":"Later"}]
    assert work.act("apply_patches", {"version":0,"changes":edits})["error"]
    assert work.text == work.base and work.version == 0
    edits[1]["before"]="Last"
    assert work.act("apply_patches", {"version":0,"changes":edits})["version"] == 1
    assert work.text == "Earlier fact\n\nLater fact"
    assert work.act("restore_draft", {"version":1,"previous":0})["version"] == 2
    assert work.text == work.base


def test_author_plans_writes_moves_and_checks_in_one_assignment():
    from openclass_core.services.teaching_agent.author import Author
    work = Author(brief={},goal="Explain a relationship",target="two paragraphs")
    seen=[]
    work.preview=seen.append
    adapter = Script([
        ("create_outline",{"goals":["definition","example"]}),
        ("write_blocks",{"version":0,"markdown":"Example."}),
        ("create_section",{"version":1,"markdown":"Definition."}),
        ("move_blocks",{"version":2,"excerpt":"Definition.","before":"Example."}),
        ("inspect_draft",{}),
        ("deliver_candidate",{"version":3})
    ])
    result=run(adapter,work)
    assert result.version==3 and work.text=="Definition.\n\nExample."
    assert len(seen)==3 and seen[0]=="Example." and seen[-1]==work.text
    assert work.first_preview_ms is not None and not work.runtime.keys()-work.tools.keys()
