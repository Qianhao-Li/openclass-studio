"""Shared checks at the last boundary before an existing-board write."""

from __future__ import annotations

from itertools import groupby

from openclass_core.models import BoardDocument
from .mutation_plan import board_document_hash


def verify_materialization(
    before: BoardDocument, after: BoardDocument, authored_blocks: list[int]
) -> None:
    """Only newly authored blocks may expand into images, charts or other nodes."""
    if before is after:
        return
    if (before.id, before.title, before.page_settings) != (after.id, after.title, after.page_settings):
        raise ValueError("The materializer changed document metadata outside the task")
    left = before.content_json
    right = after.content_json
    if {k: v for k, v in left.items() if k != "content"} != {
        k: v for k, v in right.items() if k != "content"
    }:
        raise ValueError("The materializer changed the document root")
    old, new = left.get("content", []), right.get("content", [])
    materialized_positions(old, new, authored_blocks)


def materialized_positions(old, new, authored_blocks):
    """Return final indices within the authored spans after rich nodes have expanded."""
    writable = set(authored_blocks)
    if old == new:
        return writable
    positions = set(range(len(new)))
    if not writable:
        raise ValueError("The materializer changed content outside the authorized blocks")
    cursor = 0
    for is_writable, group in groupby(range(len(old)), key=writable.__contains__):
        indices = list(group)
        if is_writable:
            continue
        first, last = indices[0], indices[-1]
        run = old[first : last + 1]
        if first == 0:
            at = 0
        elif last == len(old) - 1:
            at = len(new) - len(run)
        else:
            at = next(
                (
                    i
                    for i in range(cursor, len(new) - len(run) + 1)
                    if new[i] == run[0] and new[i : i + len(run)] == run
                ),
                -1,
            )
        if at < cursor or new[at : at + len(run)] != run:
            raise ValueError("The materializer changed content outside the authorized blocks")
        cursor = at + len(run)
        positions.difference_update(range(at, cursor))
    return positions


def verify_write_result(before: BoardDocument, after: BoardDocument, audit: dict[str, object]) -> None:
    """Text, named-value and component editors submit the exact checked candidate."""
    if (before.id, before.title, before.page_settings) != (after.id, after.title, after.page_settings):
        raise ValueError("The board edit changed document metadata outside its scope")
    if audit.get("document_hash_before") != board_document_hash(before):
        raise ValueError("The board edit was prepared for a different document revision")
    if audit.get("document_hash_after") != board_document_hash(after):
        raise ValueError("The board edit candidate differs from the verified result")
