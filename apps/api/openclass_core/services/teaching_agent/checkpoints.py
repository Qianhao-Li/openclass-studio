"""Short-lived, actor- and branch-bound proposals outside the course archive."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import time

from openclass_core.services.ridoc_v3 import RidocV3ConflictError

_turn = ContextVar("course_draft_turn",default=None)


def digest(data):
    return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


@contextmanager
def bind_turn(context, archive, request):
    token = _turn.set(Turn(context,archive,request))
    try:
        yield _turn.get()
    finally:
        _turn.reset(token)


def current():
    return _turn.get()


@dataclass
class Turn:
    context: object
    archive: object
    request: object
    additional: dict = field(default_factory=dict)
    pending: str = ""
    consumed: str = ""
    work_keys: set = field(default_factory=set)

    @property
    def key(self):
        c = self.context
        store = c.store
        return digest([c.owner_user_id,getattr(store,"actor_user_id",c.owner_user_id),
            type(store).__name__,getattr(store,"repository_id",""),c.package_id,c.lesson_id,
            self.archive.package.lessons[c.lesson_id].current_branch])

    @property
    def revision(self):
        return self.archive.revision.value

    @contextmanager
    def db(self):
        path = Path(self.context.store.database_path).with_suffix(".teaching-drafts.sqlite3")
        db = sqlite3.connect(path,timeout=10)
        try:
            with db:
                db.execute("""CREATE TABLE IF NOT EXISTS teaching_draft(
                    owner_scope TEXT, code TEXT, revision TEXT, expires REAL, body TEXT,
                    PRIMARY KEY(owner_scope,code))""")
                db.execute("DELETE FROM teaching_draft WHERE expires<=?",(time.time(),))
                yield db
        finally:
            db.close()

    def save(self, code, data, revision=None):
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO teaching_draft VALUES (?,?,?,?,?)",
                       (self.key,code,revision or self.revision,time.time()+86400,json.dumps(data,ensure_ascii=False)))

    def load(self, code, *, required=True):
        with self.db() as db:
            row = db.execute("SELECT revision,body FROM teaching_draft WHERE owner_scope=? AND code=?",
                             (self.key,code)).fetchone()
        if not row or row[0]!=self.revision:
            if required:
                raise RidocV3ConflictError("This preview has expired or the course changed. Generate a new preview.")
            return None
        return json.loads(row[1])

    def preview(self, changes):
        code = secrets.token_hex(7)
        self.save(code,changes,revision="awaiting_commit")
        self.pending=code
        return code

    def saved(self, revision):
        # A checkpoint write failure after durable CAS must not report a failed save.
        try:
            self._finish(revision)
        except sqlite3.Error:
            import logging
            logging.getLogger(__name__).warning("Draft cleanup deferred after course commit")

    def _finish(self, revision):
        if not (self.pending or self.consumed or self.work_keys):
            return
        with self.db() as db:
            if self.pending:
                db.execute("UPDATE teaching_draft SET revision=? WHERE owner_scope=? AND code=? AND revision='awaiting_commit'",
                           (revision,self.key,self.pending))
            for code in self.work_keys | {self.consumed}:
                if code:
                    db.execute("DELETE FROM teaching_draft WHERE owner_scope=? AND code=?", (self.key,code))

    def check(self):
        self.context.assert_current()

    def checkpoint(self, work, identity):
        """Resume the same authorized input on retry. Never persist provider messages or originals."""
        if self.request.history_branch_action:
            return
        key = "work:" + digest([identity,self.revision,work.base,work.target,work.goal,
                              self.request.message, self.request.text_model.model_dump(mode="json") if self.request.text_model else None])
        self.work_keys.add(key)
        try:
            state = self.load(key,required=False)
        except sqlite3.Error:
            return
        if state:
            work.text = state["draft"]
            work.version = state["version"]
            work.revisions[work.version] = work.text
            work.context.update(resumed=True,version=work.version,draft=work.text)
        def save(w, name):
            if name in {"write_blocks","create_section","apply_patch","apply_patches","move_blocks","restore_draft"}:
                self.check()
                try:
                    self.save(key,{"version":w.version,"draft":w.text})
                except sqlite3.Error:
                    return
        work.observer=save


def prepare_related(store, owner, package, lesson, transaction, revision):
    turn = current()
    if not turn or not turn.additional:
        return []
    c=turn.context
    if (store is not c.store or owner!=c.owner_user_id or package!=c.package_id or lesson!=c.lesson_id
        or revision!=turn.revision or turn.request.history_branch_action):
        raise RidocV3ConflictError("Course edit scope changed")
    appenders=[]
    for key, document in turn.additional.items():
        if key==lesson or key not in turn.archive.package.lessons:
            raise RidocV3ConflictError("Invalid course edit target")
        store.commit_document(owner_user_id=owner,package_id=package,lesson_id=key,expected_revision=revision,
            transaction_id="group-"+digest([transaction,key]),document=document,source="ai",
            label="Reviewed course edit",_collect=appenders)
    if len(appenders)!=len(turn.additional):
        raise RidocV3ConflictError("The course edit no longer matches the preview")
    return appenders


def paused_text(owner, lesson):
    """Read only unexpired pre-retirement text. Old jobs cannot run or write a course."""
    from openclass_core.services import workspace_state
    from openclass_core.services.lesson_access import authorize_lesson

    package = authorize_lesson(owner, lesson)
    if not package:
        return None
    store = workspace_state.get_ridoc_workspace_store()
    scope = digest([type(store).__name__, owner, getattr(store, "actor_user_id", owner),
                    getattr(store, "repository_id", ""), package, lesson])
    path = Path(store.database_path).with_suffix(".teaching-drafts.sqlite3")
    if not path.is_file():
        return None
    from contextlib import closing
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='lesson_arrangement'").fetchone():
            return None
        row = db.execute("SELECT body FROM lesson_arrangement WHERE scope=? AND status='paused' AND expires>?",
                         (scope, time.time())).fetchone()
    if not row:
        return None
    data = json.loads(row[0])
    steps, boards = data.get("steps", []), data.get("boards", {})
    drafts = []
    for i, step in enumerate(steps):
        drafts.append(dict(number=i+1, prompt=step.get("prompt", ""), answer=step.get("answer", ""),
                           board=boards.get(str(i), "")))
    return {"drafts": drafts} if drafts else None
