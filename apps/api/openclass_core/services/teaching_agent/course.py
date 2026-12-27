"""Course-level investigations and explicit, atomic, multi-lesson text corrections."""
from __future__ import annotations

from collections import OrderedDict, defaultdict
from copy import deepcopy
from dataclasses import dataclass
from threading import Lock

from pydantic import Field

from openclass_core.services.rich_document import rebuild_document_from_content_json, looks_like_html_content
from .checkpoints import digest
from .workspace import Input, Workspace, Browse, Search, protected


@dataclass(frozen=True)
class Entry:
    lesson: str
    path: tuple
    field: str
    heading: str
    text: str
    writable: bool


_cache = OrderedDict()
_lock = Lock()


def _entries(identity, document, lesson_id, title):
    # Incremental reuse only within the same actor, package and exact document tree.
    key = (identity, lesson_id, title, digest(document.content_json))
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    result, heads = [], []

    def walk(node, path, editable=True):
        kind = node.get("type")
        attrs = node.get("attrs", {})
        if kind=="heading":
            depth=max(1,min(int(attrs.get("level",1)),6))
            heads[depth-1:]=["".join(child.get("text","") for child in node.get("content",[]))[:150]]
        if kind in ("text","inlineMath","blockMath"):
            field="text" if kind=="text" else "latex"
            value=node.get("text","") if kind=="text" else attrs.get("latex","")
            if isinstance(value,str) and value.strip():
                result.append(Entry(lesson_id,path,field," / ".join([title,*heads]),value,
                    editable and not any(mark.get("type") in {"link","citation"} for mark in node.get("marks",[]))))
            return
        # Rich object payloads, source markers, computed tables and code are not editable text.
        if kind not in ("doc","heading","paragraph","blockquote","bulletList","orderedList","listItem","table","tableRow","tableCell","tableHeader"):
            return
        for i, child in enumerate(node.get("content",[])):
            walk(child,(*path,i),editable and kind!="table")
    walk(document.content_json,())
    entries = tuple(result)
    if sum(len(e.text) for e in entries) <= 250000:
        with _lock:
            _cache[key]=entries
            while len(_cache)>64:
                _cache.popitem(last=False)
    return entries


class Replacement(Input):
    number: int = Field(ge=1)
    before: str = Field(min_length=1,max_length=3500)
    after: str = Field(min_length=1,max_length=6000)


class Proposal(Input):
    changes: list[Replacement] = Field(min_length=1,max_length=32)
    note: str = Field(default="",max_length=600)


class Report(Input):
    passages: list[int] = Field(min_length=1,max_length=16)
    answer: str = Field(min_length=1,max_length=8000)


def course_index(turn):
    from openclass_core.services.ridoc_workspace_store import current_branch_document
    rows,documents=[],{}
    for n,lesson_id in enumerate(turn.archive.package.lesson_order,1):
        graph=turn.archive.package.lessons[lesson_id]
        doc=current_branch_document(turn.archive,lesson_id)
        documents[lesson_id]=doc
        rows.extend(_entries(turn.key,doc,lesson_id,f"{n}. {graph.title}"))
    return rows,documents


def bind_edits(proposal, rows, documents):
    by_target=defaultdict(list)
    replacements=[]
    if sum(len(c.before)+len(c.after) for c in proposal.changes)>16000:
        raise ValueError("preview_too_long")
    for edit in proposal.changes:
        if edit.number>len(rows):
            raise ValueError("unknown_target")
        row=rows[edit.number-1]
        if (not row.writable or not edit.after.strip() or edit.before==edit.after or
            looks_like_html_content(edit.after) or protected(edit.before) or protected(edit.after)):
            raise ValueError("protected_or_invalid_change")
        start=row.text.find(edit.before)
        if start<0 or row.text.find(edit.before,start+1)>=0:
            raise ValueError("read_an_unambiguous_excerpt")
        by_target[row].append((start,start+len(edit.before),edit.after))
        replacements.append((row.heading,edit.before,edit.after))
    trees={}
    for row, edits in by_target.items():
        if row.lesson not in trees:
            trees[row.lesson]=deepcopy(documents[row.lesson].content_json)
        node=trees[row.lesson]
        for i in row.path:
            node=node["content"][i]
        target=node if row.field=="text" else node["attrs"]
        if target[row.field]!=row.text:
            raise ValueError("stale_target")
        limit=len(row.text)
        for start,end,after in sorted(edits,reverse=True):
            if end>limit:
                raise ValueError("overlapping_changes")
            target[row.field]=target[row.field][:start]+after+target[row.field][end:]
            limit=start
    from openclass_core.services.board_change_review import review_board_change
    result={}
    for key,tree in trees.items():
        doc=documents[key]
        draft=rebuild_document_from_content_json(doc,tree)
        checked=review_board_change(doc,draft,authored=True)
        if digest(checked.content_json)!=digest(tree):
            raise ValueError("projection_changed_unreviewed_content")
        result[key]=checked
    return result,replacements


class CourseWorkspace(Workspace):
    def __init__(self, turn, goal, *, editing, activity=None, cancelled=None):
        self.rows,self.documents=course_index(turn)
        self.proposal=None
        self.report=None
        super().__init__(goal=goal,target="Current course, visible branches",
            passages=[(r.heading,r.text) for r in self.rows],validate=turn.check,
            cancelled=cancelled,activity=activity)
        self.tools.pop("deliver_candidate")
        self.tools["inspect_course"]=(Browse,"Browse saved lessons and their passage number ranges.")
        self.tools["inspect_dependencies"]=(Search,"Locate occurrences of a symbol, term or premise across these lessons. Read the actual matches.")
        self.tools["report_course"]=(Report,"Conclude a read-only investigation with a supported answer and read passage numbers.")
        if editing:
            self.tools["propose_changes"]=(Proposal,"Propose an atomic list of text or formula changes to actually read passages. Preview only.")
        self.instruction = """
This is a COURSE assignment. Inspect related passages across the selected course. Batch-read independent
passages by number. Verify terms in context and distinguish hypotheses from established dependencies.
For read-only questions conclude with report_course. For a requested correction use propose_changes once
with all exact text replacements in the authorized lessons. Do not change unrelated examples or fields.
Identify missing evidence explicitly. Never claim that you saved a preview. After an accepted report
or proposal stop calling tools and acknowledge completion. This replaces deliver_candidate."""

    def execute(self,name,data):
        if name=="inspect_course":
            ranges={}
            for i,row in enumerate(self.rows,1):
                item=ranges.setdefault(row.lesson,dict(lesson=row.heading.split(" / ")[0],first=i))
                item["last"]=i
            return {"lessons":list(ranges.values())[data.start-1:data.start+49],"total":len(ranges)}
        if name=="inspect_dependencies":
            return super().execute("find_passages",data)
        if name=="report_course":
            if not data.answer.strip() or any(i not in self.read for i in data.passages):
                return {"error":"read_sources_first"}
            self.report=data
            self.submission=data
            return {"report_received":True}
        if name=="propose_changes":
            for change in data.changes:
                if not any(change.before in w["text"] for w in self.read.get(change.number,{}).values()):
                    return {"error":"read_the_actual_target", "number":change.number}
            try:
                bind_edits(data,self.rows,self.documents)
            except ValueError as error:
                return {"error":"invalid_change","reason":str(error)[:180]}
            self.proposal=data
            self.submission=data
            return {"preview_ready":True}
        return super().execute(name,data)
