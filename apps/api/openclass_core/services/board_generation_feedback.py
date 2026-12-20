from contextvars import ContextVar
from functools import wraps
import logging
import sqlite3

from openclass_core.services.interface_locale import current_interface_locale


_board_repairs = ContextVar("board_repairs", default=None)


def capture_board_repairs(function):
    @wraps(function)
    def run(*args, **kwargs):
        if _board_repairs.get() is not None:
            return function(*args, **kwargs)
        token = _board_repairs.set([])
        try:
            return function(*args, **kwargs)
        finally:
            _board_repairs.reset(token)
    return run


def current_board_repairs():
    return _board_repairs.get()


def retain_board_review(store, *, owner_user_id, package_id, lesson_id, turn_id, request, response):
    scope = dict(owner_user_id=owner_user_id, package_id=package_id, lesson_id=lesson_id, turn_id=turn_id)
    try:
        store.stage_runtime_turn(**scope, state="review_pending",
            payload={"session_id": request.session_id, "input_event_id": request.input_event_id,
                     "board_validation": response.board_review_draft, "expected_revision": response.ridoc_revision})
    except (sqlite3.Error, OSError):
        logging.getLogger(__name__).warning("The saved board's review draft could not be retained.")
        try:
            store.clear_runtime_turn(**scope)
        except (sqlite3.Error, OSError):
            logging.getLogger(__name__).warning("The saved board's runtime status could not be cleared.")


def generation_notice(*, sections=(), pages=(), visual_count=0, block_count=0):
    locale = current_interface_locale()
    sections = list(dict.fromkeys(section for section in sections if section))
    pages = sorted(set(page for page in pages if type(page) is int))
    lines = []
    if sections:
        names = "、".join(sections) if locale == "zh-CN" else ", ".join(sections)
        lines.append({
            "zh-CN": f"以下小节待补充或核对，{names}。",
            "fr": f"Les sections {names} restent à compléter ou à vérifier.",
        }.get(locale, f"The following sections still need work or review. {names}."))
    if visual_count:
        locations = ", ".join(map(str, pages))
        line = {
            "zh-CN": f"有 {visual_count} 项插图待补充。",
            "fr": f"{visual_count} illustration(s) à compléter.",
        }.get(locale, f"{visual_count} illustration(s) still to be added.")
        if locations:
            line += {
                "zh-CN": f" 涉及 PDF 第 {locations} 页。",
                "fr": f" Pages {locations} du PDF.",
            }.get(locale, f" PDF pages {locations}.")
        lines.append(line)
    if block_count:
        lines.append({
            "zh-CN": f"有 {block_count} 处内容待核对，已在板书中标出。",
            "fr": f"{block_count} passage(s) à vérifier, signalés dans le document.",
        }.get(locale, f"{block_count} passage(s) still need review and are marked in the board."))
    return " ".join(lines)
