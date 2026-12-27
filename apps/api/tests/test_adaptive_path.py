from datetime import datetime, timezone

import pytest

from openclass_core.services.learner.adaptive import next_step, path_for_lesson
from openclass_core.services.learner import continuity


def trial(day, grade="correct", hint=False, question="one", method="key"):
    return dict(id=str(day), result=grade, method=method,hint_used=hint,question_key=question,
                answered_at=f"2026-11-{day:02}T01:00:00+00:00")


@pytest.mark.parametrize("answers,next_action", [
    ([trial(1,"incorrect")],"repair_step"),
    ([trial(1,"incorrect"),trial(2,"partial")],"diagnose_prerequisite"),
    ([trial(2,hint=True)],"fade_hint"),
    ([trial(2,method="self")],"fade_hint"),
    ([trial(1),trial(2,question="two")],"advance"),
    ([trial(1),trial(2)],"new_example"),
    ([trial(1,"incorrect"),trial(2,"pending")],"repair_step"),
    ([trial(1,"incorrect"),trial(2,"void"),trial(3)],"new_example")
])
def test_next_learning_action(answers,next_action):
    now=datetime(2026,11,3,12,tzinfo=timezone.utc)
    assert next_step(answers,"UTC",now)["next"]==next_action


def test_delayed_and_opt_out():
    assert next_step([trial(1)],"UTC",datetime(2026,11,6,tzinfo=timezone.utc))["next"]=="delayed_transfer"
    assert next_step([trial(1,"pending")],"UTC") is None
    assert path_for_lesson(None, "u", "l", [], {"personalize":False})==[]


def test_writer_only_sees_strategy(monkeypatch):
    from openclass_core.services.learner.adaptive import writing_guidance
    monkeypatch.setattr(continuity,"teaching_input",lambda:{"personal_review":{"learning_path":[
        {"goal":"PRIVATE GOAL","next":"fade_hint"}],"recent_practice":["PRIVATE ANSWER"]}})
    strategy=writing_guidance()
    assert "hint" in strategy and "PRIVATE" not in strategy
