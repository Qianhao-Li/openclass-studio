"""Resolve curriculum entries independently of the interface language or the course author."""

import json
from functools import lru_cache
from pathlib import Path
import re

from . import memory_schema
from .skill_match import normalized, matches
from .store import digest, connection, owned, missing, conflict, preferences, stamp
from .adaptive import next_step


@lru_cache(maxsize=1)
def catalog():
    spec = json.loads(
        Path(__file__).with_name("curriculum.json").read_text(encoding="utf-8")
    )
    by_id = {}
    terms = {}
    for item in spec["skills"]:
        key = item["id"]
        if key in by_id or not set(item["requires"]) <= by_id.keys():
            raise ValueError("Duplicate or unordered prerequisite")
        by_id[key] = item
        for label in [*item["names"].values(), *item["aliases"]]:
            terms.setdefault(normalized(label), set()).add(key)
    return spec["version"], by_id, terms


def resolve(text, *, phrase=False):
    value = normalized(text)
    if not value:
        return None
    _, by_id, names = catalog()
    exact = names.get(value)
    if exact:
        return next(iter(exact)) if len(exact) == 1 else None
    if not phrase:
        return None
    found = {name for name in names if matches(name, value)}
    candidates = set()
    for name in found:
        if not any(name != other and name in other for other in found):
            candidates.update(names[name])
    if len(candidates) > 1:
        # A compound request can name a prerequisite inside the target.
        candidates -= set().union(*(set(by_id[k]["requires"]) for k in candidates))
    return next(iter(candidates)) if len(candidates) == 1 else None


def aliases(terms):
    key = next((k for t in terms if (k := resolve(t))), None)
    if not key:
        return terms
    item = catalog()[1][key]
    return list(dict.fromkeys([*terms, *item["names"].values(), *item["aliases"]]))


def shape(text):
    return digest(
        " ".join(re.sub(r"[+\-−]?\d+(?:[.,]\d+)?", "#", normalized(text)).split())
    )


def signature(row):
    return digest([row["question_key"], row["content_json"], row["goal_id"]])


def link(db, owner, key, skill, *, family=""):
    if skill not in catalog()[1]:
        return
    row = db.execute(
        "SELECT * FROM learner_checks WHERE id=? AND owner_user_id=?", (key, owner)
    ).fetchone()
    if not row:
        return
    memory_schema.install(db)
    db.execute(
        """INSERT OR REPLACE INTO learner_memory_links VALUES(?,?,?,?,?,?)""",
        (
            owner,
            key,
            skill,
            family or shape(json.loads(row["content_json"])["question"]),
            signature(row),
            catalog()[0],
        ),
    )


def infer(db, owner, key, title, question, *, trusted=False):
    # Arbitrary identifiers supplied by imported interactive artifacts never confer equivalence.
    exact = resolve(title)
    subject = resolve(question, phrase=True)
    focus = exact or (resolve(title, phrase=True) if trusted else None)
    if focus and (not subject or focus == subject) and (trusted or subject == focus):
        link(db, owner, key, focus)


def approve(owner, check, skill, family, version, fingerprint):
    from .memory_store import ensure, bump

    with connection(True, owner=owner) as db:
        ensure(db)
        row = owned(db, "learner_checks", owner, check)
        if (
            not row["answered_at"]
            or row["version"] != version
            or fingerprint != signature(row)
        ):
            raise conflict("Refresh this assessment before linking a skill")
        previous = db.execute(
            "SELECT skill FROM learner_memory_links WHERE owner_user_id=? AND check_id=?",
            (owner, check),
        ).fetchone()
        if skill:
            if skill not in catalog()[1]:
                raise missing()
            link(
                db,
                owner,
                check,
                skill,
                family=digest([skill, normalized(family)]) if family.strip() else "",
            )
        else:
            db.execute(
                "DELETE FROM learner_memory_links WHERE owner_user_id=? AND check_id=?",
                (owner, check),
            )
        bump(db, owner)
        return {"linked": bool(skill), "previous": previous[0] if previous else None}


def lookup(db, owner, skill, limit=120):
    if not skill or not memory_schema.present(db):
        return []
    rows = db.execute(
        """SELECT c.id,c.goal_id,c.question_key,c.content_json,c.result,c.method,c.answered_at,
        c.hint_used,g.title,l.fingerprint AS binding,l.family FROM learner_memory_links l
        JOIN learner_checks c ON c.id=l.check_id AND c.owner_user_id=l.owner_user_id
        JOIN learner_goals g ON g.id=c.goal_id AND g.owner_user_id=c.owner_user_id
        WHERE l.owner_user_id=? AND l.skill=? AND l.catalog=? AND g.retained=1
        AND c.result NOT IN ('void','pending') AND c.method!='step' AND c.answered_at IS NOT NULL
        ORDER BY c.answered_at DESC,c.id DESC LIMIT ?""",
        (owner, skill, catalog()[0], limit),
    ).fetchall()
    return [r for r in rows if signature(r) == r["binding"]]


def status(db, owner, skill, zone):
    rows = lookup(db, owner, skill)
    return (
        next_step([{**r, "question_key": r["family"]} for r in reversed(rows)], zone)
        if rows
        else None
    )


def prerequisite(db, owner, skill):
    if not skill:
        return []
    _, items, _ = catalog()
    result = []
    for k in items[skill]["requires"]:
        step = status(db, owner, k, preferences(db, owner)["timezone"])
        if step:
            result.append(
                dict(
                    skill=items[k]["names"]["en"],
                    state=step["state"],
                    role="prerequisite",
                )
            )
    return result


def overview(owner):
    with connection() as db:
        zone = preferences(db, owner)["timezone"]
        _, items, _ = catalog()
        states = []
        for key, item in items.items():
            step = status(db, owner, key, zone)
            states.append(
                {
                    "id": key,
                    "names": item["names"],
                    "requires": item["requires"],
                    "state": step["state"] if step else "unchecked",
                    "next": step["next"] if step else None,
                    "evidence": step["evidence_count"] if step else 0,
                    "days": step["independent_days"] if step else 0,
                }
            )
        index = {}
        if memory_schema.present(db):
            index = {
                r[0]: r[1]
                for r in db.execute(
                    "SELECT check_id,skill FROM learner_memory_links WHERE owner_user_id=? AND catalog=?",
                    (owner, catalog()[0]),
                )
            }
        attempts = db.execute(
            """SELECT c.* FROM learner_checks c JOIN learner_goals g ON c.goal_id=g.id AND g.owner_user_id=c.owner_user_id
            WHERE c.owner_user_id=? AND g.retained=1 AND c.answered_at IS NOT NULL AND c.result NOT IN ('pending','void')
            AND c.method!='step' ORDER BY c.answered_at DESC,c.id DESC LIMIT 80""",
            (owner,),
        ).fetchall()
        return {
            "catalog": catalog()[0],
            "skills": states,
            "checks": [
                dict(
                    id=r["id"],
                    version=r["version"],
                    fingerprint=signature(r),
                    question=json.loads(r["content_json"])["question"][:240],
                    skill=index.get(r["id"], ""),
                )
                for r in attempts
            ],
        }


FORMS = (
    "infer a missing input",
    "compare two situations",
    "explain an incorrect argument",
    "interpret a table or diagram",
    "choose a counterexample",
    "predict the effect of changing one assumption",
)


def remember_exercise(db, owner, src, request, answer):
    skill = resolve(request, phrase=True)
    if not skill or not answer.strip():
        return
    # Deliberately keep only digests, not the questions or their numbers.
    db.execute(
        "INSERT OR IGNORE INTO learner_memory_issued VALUES(?,?,?,?,?,?,?)",
        (
            owner,
            src.lesson,
            src.node,
            skill,
            shape(answer),
            digest(re.findall(r"[+-]?\d+", answer)),
            stamp(),
        ),
    )
    db.execute(
        """DELETE FROM learner_memory_issued WHERE owner_user_id=? AND skill=? AND rowid NOT IN
        (SELECT rowid FROM learner_memory_issued WHERE owner_user_id=? AND skill=? ORDER BY created DESC LIMIT 10)""",
        (owner, skill, owner, skill),
    )


def variation(db, owner, skill):
    if not skill:
        return {}
    # Numeric samples are compared locally. No previous prompts or raw values leave the store.
    seen = lookup(db, owner, skill, 10)
    previous = (
        db.execute(
            """SELECT shape,params FROM learner_memory_issued WHERE owner_user_id=? AND skill=?
        ORDER BY created DESC LIMIT 10""",
            (owner, skill),
        ).fetchall()
        if memory_schema.present(db)
        else []
    )
    if not seen and not previous:
        return {}
    index = (len(seen) + len(previous)) % len(FORMS)
    if previous:
        index = int(
            digest([previous[0]["shape"], previous[0]["params"], len(previous)])[:8], 16
        ) % len(FORMS)
    return {
        "previous_families": len({r["family"] for r in seen}),
        "suggested_form": FORMS[index],
        "parameter_seed": int(
            digest([skill, len(previous), [r["params"] for r in previous]])[:4], 16
        )
        % 79
        + 11,
        "instruction": "Choose a different setting, representation and input values. Ask one fresh question, then wait.",
    }
