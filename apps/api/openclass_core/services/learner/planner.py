"""Translate an explicitly requested review into filters; only stored evidence selects goals."""

import json
from datetime import date, datetime, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator

from openclass_core.models import AIModelSelection

from .assessment import role, selected_model
from .models import Input
from .records import overview
from .search import rank_candidates
from .store import connection


class ReviewRequest(Input):
    request: str = Field(min_length=1, max_length=1000)
    language: str = Field(default="en", max_length=64)
    text_model: AIModelSelection | None = None


class ReviewFilters(Input):
    topic: str = Field(default="", max_length=300)
    equivalents: list[str] = Field(default_factory=list, max_length=3)
    since: date | None = None
    until: date | None = None
    evidence: Literal["any", "mistakes", "hints", "mistakes_or_hints"] = "any"
    status: Literal["any", "needs_practice", "due"] = "any"

    @model_validator(mode="after")
    def valid_dates(self):
        if self.since and self.until and self.since > self.until:
            raise ValueError("Review dates must be ordered.")
        return self


def suggest(owner, req):
    current = overview(owner)
    zone = ZoneInfo(current["preferences"]["timezone"])
    if not current["goals"]:
        return {"goals": [], "filters": None}
    selection = selected_model(owner, req.text_model)
    filters = role(
        owner,
        selection,
        ReviewFilters,
        """
Parse a learner's explicit request for a personal review into optional filters. Only a named
subject, concept or skill belongs in topic. For a named topic only, equivalents may include precise
translations into the other interface languages (Simplified Chinese, English and French).
Never include broader or related concepts. Generic references to earlier material or performance
leave topic empty. Use inclusive calendar dates in the supplied timezone for when an attempt
happened. 'Last month' is the previous calendar month. 'Due today' uses status due with no
attempt-date filter. Ask for weaknesses only when requested. Use evidence mistakes for explicit wrong answers, hints for explicit hint use, and mistakes_or_hints when either qualifies. Never invent goals, dates or answers.""",
        {
            "request": req.request,
            "today": datetime.now(timezone.utc).astimezone(zone).date().isoformat(),
            "timezone": zone.key,
        },
    )
    return {
        "goals": match_goals(owner, current, filters, zone),
        "filters": filters.model_dump(mode="json"),
    }


def match_goals(owner, current, filters, zone):
    from . import skills
    from .skill_match import describes, lesson_candidates
    from .store import visible

    clause, args = visible(owner)
    names = (
        [filters.topic] + [n for n in filters.equivalents if 1 < len(n) <= 80]
        if filters.topic
        else []
    )
    names=skills.aliases(names)
    with connection() as conn:
        links={r["id"] for r in skills.lookup(conn,owner,skills.resolve(filters.topic,phrase=True))} if filters.topic else set()
        adjacent = lesson_candidates(conn, owner, names)
        rows = conn.execute(
            f"""SELECT c.id,c.goal_id,c.content_json,c.feedback,c.answered_at,c.result,c.hint_used FROM learner_checks c
             JOIN learner_goals g ON c.goal_id=g.id AND c.owner_user_id=g.owner_user_id WHERE g.owner_user_id=? AND {clause}
             AND c.answered_at IS NOT NULL AND c.result NOT IN ('pending','void') AND c.method<>'step' ORDER BY c.answered_at DESC,c.id""",
            (owner, *args),
        ).fetchall()
    recent = {}
    for row in rows:
        day = datetime.fromisoformat(row["answered_at"]).astimezone(zone).date()
        if (
            filters.since
            and day < filters.since
            or filters.until
            and day > filters.until
        ):
            continue
        wrong, aided = row["result"] == "incorrect", bool(row["hint_used"])
        if (
            filters.evidence == "mistakes"
            and not wrong
            or filters.evidence == "hints"
            and not aided
            or filters.evidence == "mistakes_or_hints"
            and not (wrong or aided)
        ):
            continue
        recent.setdefault(row["goal_id"], row)
    items = []
    for goal in current["goals"]:
        evidence = recent.get(goal["id"])
        if (
            filters.status == "due"
            and not goal["due"]
            or filters.status == "needs_practice"
            and goal["state"] not in {"checking", "practice"}
        ):
            continue
        if (
            filters.since
            or filters.until
            or filters.status == "needs_practice"
            or filters.evidence != "any"
        ) and not evidence:
            continue
        text = goal["title"]
        linked = False
        if evidence:
            text += "\n" + json.loads(evidence["content_json"])["question"]
        if names and not (evidence and evidence["id"] in links) and not any(describes(n, text) for n in names):
            if goal["lesson_id"] not in adjacent:
                continue
            linked = True
        if evidence:
            text += "\n" + evidence["feedback"]
        items.append(
            {
                "id": goal["id"],
                "text": text,
                "evidence_date": evidence["answered_at"] if evidence else None,
                "state": goal["state"],
                "due": goal["due"],
                "title": goal["title"],
                "lesson_match_only": linked,
            }
        )
    items.sort(
        key=lambda i: (i["state"] == "practice", i["due"], i["evidence_date"] or ""),
        reverse=True,
    )
    if filters.topic:
        if len(items) > 1:
            rank, _, _ = rank_candidates(owner, " ".join(names), items, True)
            indices = dict.fromkeys(
                [*(index for index, _ in rank.most_common(20)), *range(len(items))]
            )
            items = [items[index] for index in indices]
        items.sort(key=lambda i: (i["lesson_match_only"],not (i["id"] in recent and recent[i["id"]]["id"] in links)))
    return [{k: v for k, v in item.items() if k != "text"} for item in items[:20]]
