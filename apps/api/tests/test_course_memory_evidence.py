"""Versioned evidence affects only the selected path and explicitly dependent ranges."""

from pathlib import Path
from types import SimpleNamespace
import json

from openclass_core.services.course_memory import position, rank, exchange_parts
from openclass_core.services.course_context import ContextPlan, search_terms
from openclass_core.services.course_context_refs import CourseReference, text_digest
from openclass_core.services.learner import embeddings
from openclass_core.models import ChatRequest
from test_ridoc_learning_sequence import Course


def test_ordinal_cases():
    for query, expected in json.loads(
        (Path(__file__).parent / "fixtures/course-memory-position.json").read_text()
    ):
        assert position(query) == expected, query


def test_semantic_scope_and_date(monkeypatch):
    def pair(text, day):
        return SimpleNamespace(
            node=SimpleNamespace(
                user_message=text, assistant_message="record", created_at=day
            )
        )

    examples = {
        "a1": pair("first", "2026-01-07"),
        "b2": pair("second", "2026-02-08"),
        "c3": pair("NEVER", "2026-03-01"),
    }
    plan = SimpleNamespace(actor="mine", exchanges=examples)

    def dense(q, texts, *, owner, timeout):
        assert "NEVER" not in str(texts) and owner == "mine"
        return [next(i for i, t in enumerate(texts) if "second" in t)], True

    monkeypatch.setattr(embeddings, "dense_ranks", dense)
    assert rank(plan, "paraphrase", ["a1", "b2"], search_terms) == ["b2"]
    assert rank(plan, "c3", ["a1", "b2"], search_terms) == []
    monkeypatch.setattr(embeddings, "dense_ranks", lambda *args, **kwargs: ([], False))
    assert rank(plan, "2026-01-07", ["a1", "b2"], search_terms)[0] == "a1"
    assert rank(plan, "2026-02-08", ["a1", "b2"], search_terms)[0] == "b2"
    assert rank(plan, "2026-12-08", ["a1", "b2"], search_terms) == []
    assert rank(plan, "second", ["a1", "b2"], search_terms) == ["b2"]


def test_explicit_dependencies_propagate_only_on_the_revised_path(tmp_path):
    course = Course(tmp_path)
    source = course.chat("constants 17 and 41")

    def link(question, base, relation, needle):
        node = course.archive().nodes[f"{course.lesson.id}/{base}"]
        start = node.assistant_message.index(needle)
        ref = CourseReference(
            node_id=base,
            part="answer",
            digest=text_digest(node.assistant_message),
            relation=relation,
            start=start,
            end=start + len(needle),
        )
        return course.write(
            "commit_turn",
            transaction_id=question,
            user_message=question,
            assistant_message="result " + question,
            decision_metadata={
                "course_references": {"version": 1, "items": [ref.model_dump()]}
            },
        )

    first = link("calculation", source, "uses", "17")
    next_step = link("prediction", first, "uses", "result")
    independent = link("independent", source, "uses", "41")
    quote = link("discussion", source, "quotes", "17")
    retrieved = link("search", source, "recalled", "17")
    course.branch("revision", retrieved)
    change = link("replace with 29", source, "replaces", "17")

    def context():
        return ContextPlan(
            course.archive(),
            course.lesson.id,
            ChatRequest(message="prediction"),
            actor="owner",
        )

    plan = context()
    assert set(plan.review) == {first, next_step}
    assert plan.review[first]["reason"] == "replaced"
    assert plan.review[next_step] == {
        "reason": "upstream",
        "via": first,
        "correction": change,
    }
    assert not set(plan.review).intersection(
        [independent, quote, retrieved, source, change]
    )
    note = next(
        n
        for n in plan.evidence("prediction", [], budget=8000)["exchanges"]
        if n["node"] == next_step
    )
    assert note["correction_evidence"]["node"] == change
    reopened = course.store.load_package("owner", package_id=course.package.id)
    commit = next(
        n for n in reopened.lessons[0].history_graph.commits if n.id == next_step
    )
    assert commit.metadata["course_context_sources"][0]["correction_id"] == change
    course.switch("main")
    assert not context().review
    assert "replace with 29" not in str(
        context().evidence("prediction", [], budget=8000)
    )


def test_unknown_material_and_manual_answer_are_not_current_reader_statements():
    node = SimpleNamespace(
        assistant_source="manual",
        user_message="I am Ada",
        assistant_message="I think so",
    )
    for author in ("contributor", "unknown"):
        for role, body in exchange_parts(SimpleNamespace(node=node, author=author)):
            assert role == "assistant" and json.loads(body)["speaker"] == author
    assert [
        r for r, _ in exchange_parts(SimpleNamespace(node=node, author="self"))
    ] == ["user", "user"]


def test_guard_against_switched_branch(tmp_path):
    import pytest
    from openclass_core.services.ridoc_v3 import RidocV3ConflictError
    course = Course(tmp_path)
    node = course.chat("question")
    request = ChatRequest(message="question", history_branch_action={
        "kind":"regenerate","source_node_id":node,"expected_branch":"main"})
    course.branch("other",node)
    with pytest.raises(RidocV3ConflictError):
        ContextPlan(course.archive(),course.lesson.id,request,actor="owner")
