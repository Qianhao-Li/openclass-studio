"""Read existing partial jobs, preserving independent citation numbers."""
from openclass_core.services.board_citations import _collect_definitions, _rewrite_markers, validate_board_citation_pairs


def join_boards(chunks):
    """Part-local citation numbers may collide. Never edit literals inside fenced examples."""
    if len(chunks) == 1:
        return chunks[0]
    merged, notes = [], []
    for chunk in chunks:
        if "[^" not in chunk:
            merged.append(chunk)
            continue
        if validate_board_citation_pairs(chunk):
            raise ValueError("Invalid independent citations")
        definitions, order, body = _collect_definitions(chunk.splitlines())
        labels = {key: str(i) for i, key in enumerate(order, len(notes)+1)}
        lines, dropped = _rewrite_markers(body, labels)
        if dropped:
            raise ValueError("Missing citation in independent section")
        merged.append("\n".join(lines).rstrip())
        notes.extend(f"[^{labels[key]}]: {definitions[key]}" for key in order)
    result = "\n\n".join(merged + (["\n".join(notes)] if notes else []))
    if validate_board_citation_pairs(result):
        raise ValueError("Inconsistent merged citations")
    return result
