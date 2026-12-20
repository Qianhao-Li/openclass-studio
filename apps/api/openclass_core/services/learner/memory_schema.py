"""Private side tables. V1 column counts and RIDOC files stay compatible."""

import os

try:
    READ_SECONDS = max(
        0.03, min(float(os.getenv("OPENCLASS_MEMORY_READ_MS", "200")) / 1000, 1.0)
    )
except ValueError:
    READ_SECONDS = 0.2
BATCH = 20
POLL = 8
# A crashed consumer cannot renew its lease. Leave time for the next poll
# and local reconciliation within the one-minute recovery target.
LEASE = 45
BACKOFF = (5, 30, 120)
UNDO_DAYS = 7
SIGNAL_DAYS = 14
DISMISS_DAYS = 30

DDL = """
CREATE TABLE IF NOT EXISTS learner_memory_permissions(
 owner_user_id TEXT PRIMARY KEY, epoch INTEGER NOT NULL DEFAULT 0, destination TEXT NOT NULL DEFAULT '',
 transfer INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS learner_memory_jobs(
 owner_user_id TEXT NOT NULL, package_id TEXT NOT NULL, lesson_id TEXT NOT NULL, event TEXT NOT NULL,
 epoch INTEGER NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL, tries INTEGER NOT NULL,
 due INTEGER NOT NULL, lease TEXT NOT NULL, created INTEGER NOT NULL, PRIMARY KEY(owner_user_id,package_id,lesson_id,event));
CREATE INDEX IF NOT EXISTS learner_job_due ON learner_memory_jobs(state,due);
CREATE TABLE IF NOT EXISTS learner_memory_use(
 owner_user_id TEXT NOT NULL, lesson_id TEXT NOT NULL, slot TEXT NOT NULL, node TEXT NOT NULL, used TEXT NOT NULL,
 PRIMARY KEY(owner_user_id,lesson_id,slot));
CREATE TABLE IF NOT EXISTS learner_memory_revisions(
 owner_user_id TEXT NOT NULL, note_id TEXT NOT NULL, version INTEGER NOT NULL, prior TEXT NOT NULL,
 valid_until INTEGER NOT NULL, PRIMARY KEY(owner_user_id,note_id));
CREATE TABLE IF NOT EXISTS learner_memory_signals(
 owner_user_id TEXT NOT NULL, topic TEXT NOT NULL, lesson_id TEXT NOT NULL, node TEXT NOT NULL, fingerprint TEXT NOT NULL,
 question TEXT NOT NULL, occurred INTEGER NOT NULL, PRIMARY KEY(owner_user_id,lesson_id,node));
CREATE TABLE IF NOT EXISTS learner_memory_dismissals(
 owner_user_id TEXT NOT NULL, topic TEXT NOT NULL, until INTEGER NOT NULL, PRIMARY KEY(owner_user_id,topic));
CREATE TABLE IF NOT EXISTS learner_memory_media(
 owner_user_id TEXT NOT NULL,id TEXT NOT NULL, lesson_id TEXT NOT NULL, source_id TEXT NOT NULL,
 source_hash TEXT NOT NULL, region TEXT NOT NULL, purpose TEXT NOT NULL, version INTEGER NOT NULL,
 check_id TEXT, created_at TEXT NOT NULL, PRIMARY KEY(owner_user_id,id));
CREATE TABLE IF NOT EXISTS learner_memory_links(
 owner_user_id TEXT NOT NULL, check_id TEXT NOT NULL, skill TEXT NOT NULL, family TEXT NOT NULL,
 fingerprint TEXT NOT NULL, catalog TEXT NOT NULL, PRIMARY KEY(owner_user_id,check_id),
 FOREIGN KEY(check_id) REFERENCES learner_checks(id) ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS learner_direct_skill ON learner_memory_links(owner_user_id,skill);
CREATE TABLE IF NOT EXISTS learner_memory_issued(
 owner_user_id TEXT NOT NULL, lesson_id TEXT NOT NULL,node TEXT NOT NULL, skill TEXT NOT NULL,
 shape TEXT NOT NULL, params TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(owner_user_id,lesson_id,node));
CREATE TABLE IF NOT EXISTS learner_memory_extensions(version INTEGER PRIMARY KEY);
INSERT OR IGNORE INTO learner_memory_extensions VALUES(1);
"""


def present(conn, table="learner_memory_extensions"):
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name=? AND type='table'", (table,)
        ).fetchone()
    )


def install(conn):
    if not present(conn):
        for sql in DDL.split(";"):
            if sql.strip():
                conn.execute(sql)


def epoch(conn, owner):
    if present(conn):
        row = conn.execute(
            "SELECT epoch FROM learner_memory_permissions WHERE owner_user_id=?",
            (owner,),
        ).fetchone()
        if row:
            return row[0]
    return 0


def revoke(conn, owner):
    install(conn)
    conn.execute(
        """INSERT INTO learner_memory_permissions(owner_user_id,epoch) VALUES(?,1)
        ON CONFLICT(owner_user_id) DO UPDATE SET epoch=epoch+1""",
        (owner,),
    )
    conn.execute(
        "DELETE FROM learner_memory_jobs WHERE owner_user_id=? AND state!='done'",
        (owner,),
    )
    conn.execute("DELETE FROM learner_memory_use WHERE owner_user_id=?", (owner,))
    if present(conn, "learner_memory_receipts"):
        conn.execute(
            "DELETE FROM learner_memory_receipts WHERE owner_user_id=?", (owner,)
        )
        conn.execute(
            "DELETE FROM learner_memory_deadlines WHERE owner_user_id=?", (owner,)
        )
