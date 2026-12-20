"""An inherited question is course material, even if its embedded author matches the reader."""

from .memory_schema import present
from .store import digest
from ..ridoc_v3 import RidocMessageNode
from ..ridoc_learning_sequence import branch_sequence
from .. import workspace_state


def mark_import(store, owner, archive):
    rows = [
        (owner, n.lesson_id, n.id)
        for n in archive.nodes.values()
        if isinstance(n, RidocMessageNode)
    ]
    if not rows:
        return
    with store._connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS learner_memory_inherited(
            owner_user_id TEXT NOT NULL,lesson_id TEXT NOT NULL,node TEXT NOT NULL,
            PRIMARY KEY(owner_user_id,lesson_id,node))""")
        db.executemany(
            "INSERT OR IGNORE INTO learner_memory_inherited VALUES(?,?,?)", rows
        )


def inherited(store, owner, archive, lesson):
    branch = archive.manifest.get("node_fork_sources", {}).get(lesson, {})
    ids = set((branch.get("direct") or {}).get("nodes", {}))
    with store._connect() as db:
        if present(db, "learner_memory_inherited"):
            ids.update(
                r[0]
                for r in db.execute(
                    "SELECT node FROM learner_memory_inherited WHERE owner_user_id=? AND lesson_id=?",
                    (owner, lesson),
                )
            )
    return ids


def branch_slot(archive, lesson):
    g = archive.package.lessons[lesson]
    b = g.branches[g.current_branch]
    # Names are editable. A receipt is usable only with its original committed node on this path.
    return digest([archive.package.id, lesson, b.creation_order, b.base_node_id])


def latest(owner, lesson):
    if not lesson:
        return "", ""
    store = workspace_state.get_ridoc_workspace_store()
    if not store.package_id_for_lesson(owner, lesson):
        return lesson, ""
    archive = store.load_archive(owner, lesson_id=lesson)
    ids = branch_sequence(archive, lesson)
    return branch_slot(archive, lesson), next(
        (
            k
            for k in reversed(ids)
            if isinstance(archive.nodes[f"{lesson}/{k}"], RidocMessageNode)
        ),
        "",
    )
