"""Compile board-ordered teaching into ordinary, complete RIDOC exchanges."""

from __future__ import annotations

import re
import unicodedata
from copy import deepcopy

from .validation import check_text, need, nonempty

STYLE = "lecture_first"
SOURCES = {
    "explain": "external_authored_lecture",
    "followup": "external_authored_followup",
    "summary": "external_authored_summary",
}
LABELS = {
    "zh": ("逐项讲解与追问", "预设追问", "本课小结"),
    "en": ("Walkthrough and questions", "Student follow-up", "Lesson recap"),
    "fr": ("Explications et questions", "Question d’élève", "Bilan du cours"),
}


def language(draft):
    return draft.get("teaching_language", draft.get("citation_language", "zh"))


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def key(text):
    return "".join(c for c in normalized(text) if c.isalnum())


def statement(block, label):
    need(
        isinstance(block, dict) and set(block) <= {"text", "items", "citations"},
        label + " 请直接写老师的 text，不要设置学生提问",
    )
    text = block.get("text")
    check_text(text)
    # Speech may contain later questions, mathematical punctuation and code.
    first = re.sub(r"\x60[^\x60]+\x60|\$[^$]+\$|https?://\S+", "", text).strip()
    first = re.split(r"[。！!\n]|\.(?=\s|$)", first, maxsplit=1)[0].strip()
    need(not re.search(r"[?？]", first), label + " 开头先给出解释，再提出问题")
    return text.strip()


def compile_draft(draft, task, *, partial=False):
    """Keep old saved drafts readable. All new batches require the lecture-first format."""
    result = deepcopy(draft)
    sections = result["sections"]
    structured = task.get("teaching_style") == STYLE or any("lecture" in s for s in sections)
    result["_lecture_first"] = structured
    if not structured:
        return result
    lang = language(result)
    need(lang in LABELS, "teaching_language 支持 zh、en、fr")
    result.setdefault("citation_language", lang)
    questions = set()
    for index, section in enumerate(sections, 1):
        label = f"{task['id']} §{index}"
        need(
            "turns" not in section and "lecture" in section,
            label + " 先写 lecture，再按需写 followups",
        )
        lead = section["lecture"]
        text = statement(lead, label)
        need(key(text) != key(section["title"]), label + " 请讲清标题中的内容")
        turns = [
            {
                "kind": "explain",
                "ask": f"{index:02d} · {section['title']}",
                "answer": text,
                "items": lead.get("items", []),
                "citations": lead.get("citations", []),
            }
        ]
        followups = section.get("followups", [])
        need(isinstance(followups, list), label + " followups 应为数组")
        for j, follow in enumerate(followups, 1):
            where = f"{label} 追问 {j}"
            need(
                isinstance(follow, dict)
                and set(follow) <= {"ask", "answer", "basis", "items", "citations"},
                where + " 请核对追问字段",
            )
            ask, answer, basis = follow.get("ask"), follow.get("answer"), follow.get("basis")
            check_text(ask)
            check_text(answer)
            need(
                nonempty(basis)
                and key(basis)
                and any(normalized(basis) in normalized(t["answer"]) for t in turns),
                where + " 的 basis 须摘自本项已经讲过的原句或片段",
            )
            question = key(ask)
            need(
                question and question not in questions and question != key(section["title"]),
                where + " 追问重复或仅复述标题",
            )
            need(
                question != key(answer)
                and all(normalized(answer) != normalized(t["answer"]) for t in turns),
                where + " 回答需推进理解，不能重复问题或照抄前文",
            )
            questions.add(question)
            turns.append(
                {
                    "kind": "followup",
                    "ask": ask.strip(),
                    "answer": answer.strip(),
                    "items": follow.get("items", []),
                    "citations": follow.get("citations", []),
                }
            )
        section["turns"] = turns
        del section["lecture"]
        section.pop("followups", None)
    # The online worker validates each checkpoint before a closing exists.
    if partial:
        return result
    closing = result["closing"]
    result["closing"] = {
        "ask": LABELS[lang][2],
        "answer": statement(closing, "小结"),
        "citations": closing.get("citations", []),
    }
    return result


def source(draft, turn):
    if not draft.get("_lecture_first"):
        return "external_authored"
    return SOURCES[turn["kind"]]
