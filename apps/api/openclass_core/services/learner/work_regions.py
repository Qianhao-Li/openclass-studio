"""A photo is evidence for an attempt. It is not the identity of the attempt."""

from .store import connection, conflict, missing, encode
from .memory_schema import present
from .memory_store import ensure, settings, bump


def version(db, owner, req):
    if not present(db, "learner_memory_work"):
        return 0
    row = db.execute(
        """SELECT revision FROM learner_memory_work WHERE owner_user_id=? AND
        lesson_id=? AND source_id=? AND fingerprint=? AND region=?""",
        (owner, req.lesson_id, req.source_id, req.fingerprint, encode(req.bounds)),
    ).fetchone()
    return row[0] if row else 0


def remove(db, owner, key):
    row = db.execute(
        "SELECT * FROM learner_memory_media WHERE owner_user_id=? AND id=?",
        (owner, key),
    ).fetchone()
    if not row:
        raise missing()
    db.execute(
        "DELETE FROM learner_memory_media WHERE owner_user_id=? AND id=?", (owner, key)
    )
    # A separately assessed text answer remains valid without the supporting image.
    db.execute(
        """UPDATE learner_checks SET result='void',version=version+1
        WHERE owner_user_id=? AND id=? AND request_id LIKE 'area-%'
        AND NOT EXISTS(SELECT 1 FROM learner_memory_media WHERE owner_user_id=? AND check_id=?)""",
        (owner, row["check_id"], owner, row["check_id"]),
    )


def reclassify(owner, req):
    from .memory_media import package

    package(owner, req.lesson_id)
    if req.purpose == "own":
        raise conflict("Confirm a new assessment to retain it")
    with connection(True, owner=owner) as db:
        ensure(db)
        if settings(db, owner, req.lesson_id)["version"] != req.expected_version:
            raise conflict("Refresh before changing image use")
        params = (
            owner,
            req.lesson_id,
            req.source_id,
            req.fingerprint,
            encode(req.bounds),
        )
        old = db.execute(
            """SELECT id FROM learner_memory_media WHERE owner_user_id=?
            AND lesson_id=? AND source_id=? AND source_hash=? AND region=?""",
            params,
        ).fetchall()
        for row in old:
            remove(db, owner, row[0])
        db.execute(
            """INSERT INTO learner_memory_work VALUES(?,?,?,?,?,1)
            ON CONFLICT(owner_user_id,lesson_id,source_id,fingerprint,region)
            DO UPDATE SET revision=revision+1""",
            params,
        )
        bump(db, owner)
        return {"removed": len(old), "revision": version(db, owner, req)}


def supplement(db, owner, req):
    if not req.attempt_id:
        return None
    row = db.execute(
        """SELECT c.id,c.result,c.version,e.criterion,l.skill,l.catalog,l.fingerprint
        FROM learner_checks c JOIN learner_memory_links l ON c.id=l.check_id AND c.owner_user_id=l.owner_user_id
        JOIN learner_memory_evaluations e ON e.check_id=c.id AND e.owner_user_id=c.owner_user_id
        WHERE c.owner_user_id=? AND c.lesson_id=? AND c.id=? AND c.answered_at IS NOT NULL""",
        (owner, req.lesson_id, req.attempt_id),
    ).fetchone()
    from .skills import catalog, signature

    if (
        not row
        or row["skill"] != req.skill
        or row["criterion"] != req.criterion
        or row["catalog"] != catalog()[0]
        or row["result"] in ("pending", "void")
        or row["version"] != req.attempt_version
    ):
        raise conflict("Choose a current attempt for this skill and assessment point")
    current = db.execute(
        "SELECT * FROM learner_checks WHERE owner_user_id=? AND id=?",
        (owner, row["id"]),
    ).fetchone()
    if row["fingerprint"] != signature(current):
        raise conflict("The assessment has changed")
    return row


def watch_source(db):
    if not present(db, "source_ingestions"):
        raise missing()
    # Older triggers voided every linked check. Only invalidate image-dependent assessments.
    for suffix, operation, condition in [
        ("delete", "DELETE", ""),
        (
            "update",
            "UPDATE OF metadata_json,owner_user_id,package_id",
            """WHEN NEW.owner_user_id<>OLD.owner_user_id OR NEW.package_id<>OLD.package_id
        OR json_extract(NEW.metadata_json,'$.content_hash') IS NOT json_extract(OLD.metadata_json,'$.content_hash')
        OR json_extract(NEW.metadata_json,'$.source_version') IS NOT json_extract(OLD.metadata_json,'$.source_version')""",
        ),
    ]:
        db.execute(f"DROP TRIGGER IF EXISTS learner_region_{suffix}")
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS learner_region_v3_{suffix} BEFORE {operation} ON source_ingestions {condition}
        BEGIN
            UPDATE learner_checks SET result='void',version=version+1
              WHERE owner_user_id=OLD.owner_user_id AND request_id LIKE 'area-%'
              AND id IN (SELECT check_id FROM learner_memory_media
              WHERE owner_user_id=OLD.owner_user_id AND source_id=OLD.id)
              AND NOT EXISTS(SELECT 1 FROM learner_memory_media m WHERE m.owner_user_id=OLD.owner_user_id
                AND m.check_id=learner_checks.id AND m.source_id<>OLD.id);
            DELETE FROM learner_memory_media WHERE owner_user_id=OLD.owner_user_id AND source_id=OLD.id;
            DELETE FROM learner_memory_work WHERE owner_user_id=OLD.owner_user_id AND source_id=OLD.id;
        END""")
