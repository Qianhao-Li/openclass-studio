"""Private write generations. Course archives never contain these tables or IDs."""

from . import memory_schema as schema

_TABLES = (
    """CREATE TABLE IF NOT EXISTS learner_memory_versions(
        owner_user_id TEXT PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS learner_memory_receipts(
        owner_user_id TEXT NOT NULL,lesson_id TEXT NOT NULL,slot TEXT NOT NULL,
        node TEXT NOT NULL,used TEXT NOT NULL,
        PRIMARY KEY(owner_user_id,lesson_id,slot,node))""",
    """CREATE TABLE IF NOT EXISTS learner_memory_deadlines(
        owner_user_id TEXT NOT NULL,id TEXT NOT NULL,lesson_id TEXT NOT NULL,
        node_id TEXT NOT NULL,fingerprint TEXT NOT NULL,source_key TEXT NOT NULL,
        kind TEXT NOT NULL,topic TEXT NOT NULL,content TEXT NOT NULL,
        zone TEXT NOT NULL,occurred TEXT NOT NULL,expires INTEGER NOT NULL,minutes INTEGER,
        PRIMARY KEY(owner_user_id,id),UNIQUE(owner_user_id,source_key))""",
    """CREATE TABLE IF NOT EXISTS learner_memory_evaluations(
        owner_user_id TEXT NOT NULL,check_id TEXT NOT NULL REFERENCES learner_checks(id) ON DELETE CASCADE,
        origin TEXT NOT NULL,criterion TEXT NOT NULL, PRIMARY KEY(owner_user_id,check_id))""",
    """CREATE TABLE IF NOT EXISTS learner_memory_work(
        owner_user_id TEXT NOT NULL,lesson_id TEXT NOT NULL,source_id TEXT NOT NULL,
        fingerprint TEXT NOT NULL,region TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(owner_user_id,lesson_id,source_id,fingerprint,region))""",
    """CREATE TABLE IF NOT EXISTS learner_memory_attempts(
        owner_user_id TEXT NOT NULL,lesson_id TEXT NOT NULL,attempt TEXT NOT NULL,
        check_id TEXT NOT NULL REFERENCES learner_checks(id) ON DELETE CASCADE,
        PRIMARY KEY(owner_user_id,lesson_id,attempt))""",
    """CREATE INDEX IF NOT EXISTS learner_memory_deadline_expiry ON learner_memory_deadlines(expires)""",
)


def install(db):
    if schema.present(db, "learner_memory_versions"):
        return
    for statement in _TABLES:
        db.execute(statement)
    # Existing settings can be upgraded from a v1 installation without rewriting any practice.
    if schema.present(db, "learner_memory_settings"):
        db.execute(
            "INSERT OR IGNORE INTO learner_memory_versions(owner_user_id) SELECT owner_user_id FROM learner_memory_settings"
        )
    db.execute(
        "INSERT OR IGNORE INTO learner_memory_receipts SELECT * FROM learner_memory_use"
    )
    # UPDATE only. Triggers during account retirement cannot recreate a deleted account.
    for table in (
        "learner_checks",
        "learner_goals",
        "learner_memory_notes",
        "learner_memory_links",
        "learner_preferences",
        "learner_memory_media",
        "learner_memory_evaluations",
    ):
        for event, src in (("INSERT", "NEW"), ("UPDATE", "NEW"), ("DELETE", "OLD")):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS evidence_{table}_{event}
            AFTER {event} ON {table} BEGIN
                UPDATE learner_memory_versions SET revision=revision+1 WHERE owner_user_id={src}.owner_user_id;
            END""")


def enroll(db, owner):
    install(db)
    db.execute(
        "INSERT OR IGNORE INTO learner_memory_versions(owner_user_id) VALUES(?)",
        (owner,),
    )


def revision(db, owner):
    if not schema.present(db, "learner_memory_versions"):
        return 0
    row = db.execute(
        "SELECT revision FROM learner_memory_versions WHERE owner_user_id=?", (owner,)
    ).fetchone()
    return row[0] if row else 0


def current(db, turn):
    from .memory_store import settings

    return (
        settings(db, turn.owner, turn.lesson) == turn.state
        and revision(db, turn.owner) == turn.evidence_version
    )
