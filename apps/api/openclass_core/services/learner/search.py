"""Search only a freshly authorized corpus. No course text is copied into a global index."""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from openclass_core.services.ridoc_v3 import RidocV3Error
from openclass_core.services.workspace_summary import workspace_summary

from .embeddings import dense_ranks
from .materials import materials
from .store import connection, owned, preferences, visible

COURSE_BATCH = 8
CJK = "\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff"
TOKEN = re.compile(f"[{CJK}]+|(?:(?![{CJK}])[^\\W_])+")


def terms(text):
    tokens = []
    for run in TOKEN.findall(unicodedata.normalize("NFKC", text).casefold()):
        if "\u3040" <= run[0] <= "\u9fff" or "\uf900" <= run[0] <= "\ufaff":
            tokens.extend(run)
            tokens.extend(a + b for a, b in zip(run, run[1:]))
        else:
            tokens.append(run)
    return tokens


def lexical_ranks(query, corpus):
    words = list(dict.fromkeys(terms(query)))[:80]
    if len(words) > 1:
        # Keep a one-character Chinese query searchable. In a longer query, a
        # single shared character or a short function word is too weak on its own.
        specific = [word for word in words if len(word) >= (2 if re.match(f"[{CJK}]", word) else 3)]
        words = specific or words
    if not corpus or not words:
        return []
    texts = [" ".join(terms(row["text"])) for row in corpus]
    # FTS is deliberately request-local. Withdrawn passages and forgotten answers
    # cannot survive in a searchable shadow table, even if a process is interrupted.
    from contextlib import closing

    with closing(sqlite3.connect(":memory:")) as db:
        try:
            db.execute("CREATE VIRTUAL TABLE passages USING fts5(body)")
        except sqlite3.OperationalError:
            frequencies = [Counter(t.split()) for t in texts]
            counts = [sum(min(3, frequency[word]) for word in words) for frequency in frequencies]
            return sorted((i for i, n in enumerate(counts) if n), key=lambda i: -counts[i])
        db.executemany("INSERT INTO passages(rowid,body) VALUES(?,?)", enumerate(texts, 1))
        expression = " OR ".join('"' + word + '"' for word in words)
        return [
            r[0] - 1
            for r in db.execute(
                "SELECT rowid FROM passages WHERE passages MATCH ? ORDER BY rank,rowid", (expression,)
            )
        ]


def rank_candidates(owner, query, corpus, use_semantic):
    lexical = lexical_ranks(query, corpus)
    # A broad search still scores every candidate lexically. Keep the optional
    # model call bounded to a mix of lexical hits and material without word overlap.
    chosen, windows = [], 0
    lexical_pool = lexical[:80]
    order = dict.fromkeys([*lexical_pool, *range(len(corpus))])
    for idx in order:
        size = max(1, (len(corpus[idx]["text"]) + 319) // 320)
        if windows + size <= 256:
            chosen.append(idx)
            windows += size
    ranked, semantic = (
        dense_ranks(query, [corpus[i]["text"] for i in chosen], owner=owner)
        if use_semantic and chosen
        else ([], False)
    )
    dense = [chosen[i] for i in ranked]
    scores = Counter()
    for ranking in (lexical, dense):
        for rank, idx in enumerate(ranking[:80], 1):
            scores[idx] += 1 / (60 + rank)
    return scores, semantic, semantic and len(chosen) < len(corpus)


def search(owner, req):
    with connection() as conn:
        zone = ZoneInfo(preferences(conn, owner)["timezone"])
        clause, args = visible(owner)
        goals = conn.execute(
            f"SELECT id,title,origin_lesson,created_at FROM learner_goals g WHERE owner_user_id=? AND {clause}",
            (owner, *args),
        ).fetchall()
        checks = conn.execute(
            f"""SELECT c.*,g.title FROM learner_checks c JOIN learner_goals g ON g.id=c.goal_id
                   WHERE c.owner_user_id=? AND {clause} AND c.answered_at IS NOT NULL AND c.result!='void'
                   ORDER BY c.answered_at DESC,c.id""",
            (owner, *args),
        ).fetchall()
    corpus = []

    def include(identity, title, text, at, **data):
        try:
            parsed = datetime.fromisoformat(at.replace("Z", "+00:00"))
            day = (
                (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc))
                .astimezone(zone)
                .date()
            )
        except (TypeError, ValueError):
            day = None
        if (req.since and (day is None or day < req.since)) or (
            req.until and (day is None or day > req.until)
        ):
            return
        corpus.append({"id": identity, "title": title, "text": text, "date": at, **data})

    for g in goals:
        include(
            g["id"],
            g["title"],
            g["title"],
            g["created_at"],
            goal_id=g["id"],
            lesson_id=g["origin_lesson"],
            kind="goal",
        )
    for c in checks:
        content = json.loads(c["content_json"])
        answer = c["answer"]
        if c["mode"] == "choice":
            answer = content["choices"][int(answer)]
        include(
            c["id"],
            content["question"],
            "\n".join((c["title"], content["question"], answer, c["feedback"])),
            c["answered_at"],
            goal_id=c["goal_id"],
            lesson_id=c["lesson_id"],
            kind="attempt",
            version=c["version"],
        )
    next_offset = None
    unavailable = set()
    if req.include_courses:
        lessons = sorted(
            (lesson for package in workspace_summary(owner).packages for lesson in package.lessons),
            key=lambda l: (l.updated_at, l.id),
            reverse=True,
        )
        end = req.course_offset + COURSE_BATCH
        if end < len(lessons):
            next_offset = end
        for lesson in lessons[req.course_offset : end]:
            try:
                items = materials(owner, lesson.id)
            except HTTPException as exc:
                if exc.status_code not in {403, 404, 409, 410}:
                    raise
                unavailable.add(lesson.id)
                continue
            except (OSError, RidocV3Error):
                unavailable.add(lesson.id)
                continue
            for item in items:
                include(
                    f"{lesson.id}/{item.ref.key}",
                    item.label,
                    "\n".join((lesson.title, item.label, item.body)),
                    item.date,
                    lesson_id=lesson.id,
                    material=item.ref.model_dump(),
                    kind=item.kind,
                )
    scores, semantic, limited = rank_candidates(owner, req.query, corpus, req.semantic)
    hits = []
    valid_passages = {}
    for idx, _ in scores.most_common(25):
        row = corpus[idx]
        if "material" in row and row["lesson_id"] not in valid_passages:
            try:
                valid_passages[row["lesson_id"]] = {
                    (m.ref.key, m.ref.digest) for m in materials(owner, row["lesson_id"])
                }
            except (OSError, RidocV3Error, HTTPException):
                valid_passages[row["lesson_id"]] = set()
                unavailable.add(row["lesson_id"])
    with connection() as conn:
        for idx, _ in scores.most_common(25):
            row = dict(corpus[idx])
            if "material" in row:
                if (row["material"]["key"], row["material"]["digest"]) not in valid_passages[
                    row["lesson_id"]
                ]:
                    continue
            else:
                try:
                    source = owned(
                        conn,
                        "learner_checks" if row["kind"] == "attempt" else "learner_goals",
                        owner,
                        row["id"],
                    )
                except HTTPException:
                    continue
                if "version" in row and row.pop("version") != source["version"]:
                    continue
            body = row.pop("text")
            at = body.casefold().find(req.query.casefold())
            start = max(0, at - 80)
            row["excerpt"] = body[start : start + 320]
            hits.append(row)
    return {
        "hits": hits,
        "semantic": semantic,
        "semantic_limited": limited,
        "unavailable_courses": len(unavailable),
        "next_course_offset": next_offset,
    }
