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


def link(db, owner, key, skill, *, family="", criterion="whole", origin="learner"):
    if skill not in catalog()[1]:
        return
    row = db.execute(
        "SELECT * FROM learner_checks WHERE id=? AND owner_user_id=?", (key, owner)
    ).fetchone()
    if not row:
        return
    from .memory_store import ensure
    from .evidence_versions import enroll

    ensure(db)
    enroll(db, owner)
    db.execute(
        "INSERT OR REPLACE INTO learner_memory_evaluations VALUES(?,?,?,?)",
        (owner, key, origin, criterion),
    )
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


def infer(db, owner, key, title, question, *, trusted=False, criterion="whole"):
    # Arbitrary identifiers supplied by imported interactive artifacts never confer equivalence.
    if not trusted:
        return
    exact = resolve(title)
    subject = resolve(question, phrase=True)
    focus = exact or (resolve(title, phrase=True) if trusted else None)
    if focus and (not subject or focus == subject):
        link(db, owner, key, focus, origin="rubric", criterion=criterion)


def approve(owner, check, skill, family, version, fingerprint, criterion="whole"):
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
                family=digest([skill, criterion, normalized(family)])
                if family.strip()
                else "",
                criterion=criterion,
            )
        else:
            db.execute(
                "DELETE FROM learner_memory_evaluations WHERE owner_user_id=? AND check_id=?",
                (owner, check),
            )
            db.execute(
                "DELETE FROM learner_memory_links WHERE owner_user_id=? AND check_id=?",
                (owner, check),
            )
        bump(db, owner)
        return {"linked": bool(skill), "previous": previous[0] if previous else None}


def lookup(db, owner, skill, limit=120):
    if not skill or not memory_schema.present(db, "learner_memory_evaluations"):
        return []
    rows = db.execute(
        """SELECT c.id,c.goal_id,c.question_key,c.content_json,c.result,c.method,c.answered_at,
        c.hint_used,g.title,l.fingerprint AS binding,l.family,e.criterion FROM learner_memory_links l
        JOIN learner_memory_evaluations e ON e.owner_user_id=l.owner_user_id AND e.check_id=l.check_id
        JOIN learner_checks c ON c.id=l.check_id AND c.owner_user_id=l.owner_user_id
        JOIN learner_goals g ON g.id=c.goal_id AND g.owner_user_id=c.owner_user_id
        WHERE l.owner_user_id=? AND l.skill=? AND l.catalog=? AND g.retained=1
        AND c.result NOT IN ('void','pending') AND c.method!='step' AND c.answered_at IS NOT NULL
        ORDER BY c.answered_at DESC,c.id DESC LIMIT ?""",
        (owner, skill, catalog()[0], limit),
    ).fetchall()
    return [r for r in rows if signature(r) == r["binding"]]


def status(db, owner, skill, zone):
    rows = [row for row in lookup(db, owner, skill) if row["criterion"] == "whole"]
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
            grouped = {}
            for entry in reversed(lookup(db, owner, key)):
                if entry["criterion"] != "whole":
                    grouped.setdefault(entry["criterion"], []).append(
                        {**entry, "question_key": entry["family"]}
                    )
            states.append(
                {
                    "id": key,
                    "names": item["names"],
                    "requires": item["requires"],
                    "criteria": [
                        dict(criterion=k, **next_step(v, zone))
                        for k, v in grouped.items()
                    ],
                    "state": step["state"] if step else "unchecked",
                    "next": step["next"] if step else None,
                    "evidence": step["evidence_count"] if step else 0,
                    "days": step["independent_days"] if step else 0,
                }
            )
        index = {}
        if memory_schema.present(db, "learner_memory_evaluations"):
            index = {
                r[0]: r
                for r in db.execute(
                    """SELECT l.check_id,l.skill,l.fingerprint,e.criterion,e.origin FROM learner_memory_links l
                    JOIN learner_memory_evaluations e ON e.owner_user_id=l.owner_user_id AND e.check_id=l.check_id
                    WHERE l.owner_user_id=? AND l.catalog=?""",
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
                    lesson_id=r["lesson_id"],
                    skill=linked[1]
                    if (linked := index.get(r["id"])) and signature(r) == linked[2]
                    else "",
                    criterion=linked[3] if linked else "whole",
                    origin=linked[4] if linked else "unconfirmed",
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


def parameter_key(text):
    values = re.findall(r"[+\-]?\d+(?:\.\d+)?", normalized(text).replace("−", "-"))
    return digest(values) if len(values) >= 3 else ""


def encountered(db, owner, skill, text):
    if not skill or not memory_schema.present(db):
        return False
    values = parameter_key(text)
    return bool(
        db.execute(
            """SELECT 1 FROM learner_memory_issued WHERE owner_user_id=? AND skill=?
        AND (shape=? OR (params<>'' AND params=?)) LIMIT 1""",
            (owner, skill, shape(text), values),
        ).fetchone()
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
            parameter_key(answer),
            stamp(),
        ),
    )
    db.execute(
        """DELETE FROM learner_memory_issued WHERE owner_user_id=? AND skill=? AND rowid NOT IN
        (SELECT rowid FROM learner_memory_issued WHERE owner_user_id=? AND skill=? ORDER BY created DESC,rowid DESC LIMIT 50)""",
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
        ORDER BY created DESC,rowid DESC LIMIT 50""",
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
        "instruction": "Use the supplied parameter_seed to vary your numerical inputs and the requested form to vary the setting. Ask one fresh question, then wait.",
    }
