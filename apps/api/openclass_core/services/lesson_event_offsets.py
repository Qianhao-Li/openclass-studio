"""Bounded in-memory offsets for append-only runtime logs. No event bodies cached."""
import json
import os
from collections import OrderedDict, deque
from threading import Lock


def _event(line):
    try:
        value = json.loads(line)
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) and value.get("id") else None


class LessonEventOffsets:
    def __init__(self):
        self._recent = OrderedDict()
        self._lock = Lock()

    def page(self, path, lesson, limit, after, contains, redact):
        with path.open("rb") as source:
            stat = os.fstat(source.fileno())
            key = (stat.st_dev, stat.st_ino, lesson)
            def selected(event):
                return event and contains(event, key="lesson_id", expected=lesson)

            with self._lock:
                pos, stamp, rows = self._recent.get(key, (0, None, deque(maxlen=2001)))
                rows = deque(rows, maxlen=2001)
            if stat.st_size < pos or (stat.st_size == pos and stamp != stat.st_mtime_ns):
                pos, rows = 0, deque(maxlen=2001)
            source.seek(pos)
            while source.tell() < stat.st_size:
                start = source.tell()
                line = source.readline(stat.st_size - start)
                if not line or not line.endswith(b"\n"):
                    break  # another process may be finishing this event
                event = _event(line)
                if selected(event):
                    rows.append((event["id"], start))
                pos = source.tell()
            with self._lock:
                self._recent[key] = (pos, stat.st_mtime_ns, rows)
                self._recent.move_to_end(key)
                while len(self._recent) > 64:
                    self._recent.popitem(last=False)

            offsets = list(rows)
            found = True
            if after:
                cursor = next((i for i, (identity, _) in enumerate(offsets) if identity == after), None)
                if cursor is None:
                    # A cold, historical cursor outside the small tail window.
                    # Preserve exact forward paging without keeping an unbounded map.
                    source.seek(0)
                    found, offsets = False, []
                    while source.tell() < pos:
                        start = source.tell()
                        event = _event(source.readline())
                        if not event:
                            if source.tell() == start:
                                break
                            continue
                        if not found:
                            found = event["id"] == after
                        elif selected(event):
                            offsets.append((event["id"], start))
                            if len(offsets) > limit:
                                break
                else:
                    offsets = offsets[cursor + 1:]
            page = offsets[:limit] if after else offsets[-limit:]
            events = []
            for identity, offset in page:
                source.seek(offset)
                event = _event(source.readline())
                if selected(event) and event["id"] == identity:
                    events.append(redact(event))
            return {"events": events, "next_cursor": events[-1]["id"] if events else after,
                    "truncated": len(offsets) > limit, "cursor_found": found}
